import numpy as np
import openai
import google.generativeai as genai
import anthropic
import os
import logging
from pathlib import Path
from joblib import dump, load
from sqlalchemy.orm import Session
from app.models import Disease
import torch
from transformers import AutoModel, AutoTokenizer

logger = logging.getLogger(__name__)
MEDICAL_DISCLAIMER = "\n\n⚠️ *Lưu ý: Kết quả chẩn đoán của chatbot chỉ mang tính chất tham khảo, không thay thế cho chỉ định của bác sĩ chuyên khoa. Vui lòng đến cơ sở y tế gần nhất nếu triệu chứng nghiêm trọng.*"

class NLPService:
    def __init__(self):
        self.artifact_path = Path(__file__).resolve().parent / 'artifacts' / 'chatbot_model.joblib'
        self.embedding_model_name = os.getenv('EMBEDDING_MODEL_NAME', 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')
        self._device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
        self._tokenizer = None
        self._embedding_model = None
        self.embedding_model = None
        self.embedding_matrix = None
        self.mode = 'embedding'
        self.diseases = []
        
        # LLM config
        self.llm_provider = os.getenv("LLM_PROVIDER", "openai").lower()
        
        # OpenAI
        openai.api_key = os.getenv("OPENAI_API_KEY", "")
        
        # Gemini
        genai.configure(api_key=os.getenv("GEMINI_API_KEY", ""))
        
        # Anthropic
        self.anthropic_client = None
        if os.getenv("ANTHROPIC_API_KEY") and os.getenv("ANTHROPIC_API_KEY") != "placeholder":
            self.anthropic_client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

        self.load_artifact_from_disk()
        if self.mode == 'embedding' and self.embedding_matrix is not None and self.diseases:
            self._load_embedding_model()

    def _load_embedding_model(self):
        if self._tokenizer is None or self._embedding_model is None:
            self._tokenizer = AutoTokenizer.from_pretrained(self.embedding_model_name)
            self._embedding_model = AutoModel.from_pretrained(self.embedding_model_name)
            self._embedding_model.to(self._device)
            self._embedding_model.eval()
        return self._tokenizer, self._embedding_model

    def _mean_pooling(self, token_embeddings, attention_mask):
        input_mask_expanded = attention_mask.unsqueeze(-1).expand(token_embeddings.size()).float()
        return torch.sum(token_embeddings * input_mask_expanded, 1) / torch.clamp(input_mask_expanded.sum(1), min=1e-9)

    def _encode_texts(self, texts):
        tokenizer, model = self._load_embedding_model()

        encoded_input = tokenizer(
            texts,
            padding=True,
            truncation=True,
            max_length=256,
            return_tensors='pt',
        )
        encoded_input = {key: value.to(self._device) for key, value in encoded_input.items()}

        with torch.inference_mode():
            model_output = model(**encoded_input)

        sentence_embeddings = self._mean_pooling(model_output.last_hidden_state, encoded_input['attention_mask'])
        sentence_embeddings = torch.nn.functional.normalize(sentence_embeddings, p=2, dim=1)
        return sentence_embeddings.cpu().numpy()

    def _build_training_text(self, disease):
        parts = [disease.name, disease.description, disease.symptoms, disease.recommended_drugs]
        return ' '.join(part.strip() for part in parts if part and part.strip()).lower()

    def _serialize_disease(self, disease):
        return {
            'id': disease.id,
            'name': disease.name,
            'description': disease.description,
            'symptoms': disease.symptoms,
            'recommended_drugs': disease.recommended_drugs,
        }

    def load_artifact_from_disk(self):
        if not self.artifact_path.exists():
            return False

        try:
            payload = load(self.artifact_path)
            self.embedding_model_name = payload.get('embedding_model_name', self.embedding_model_name)
            self._tokenizer = None
            self._embedding_model = None
            self.mode = 'embedding'
            if 'embedding_matrix' in payload:
                self.embedding_matrix = np.asarray(payload['embedding_matrix'], dtype=np.float32)
            else:
                self.mode = 'tfidf'
                self.embedding_matrix = payload.get('tfidf_matrix')
                self.vectorizer = payload.get('vectorizer')
            self.diseases = payload['diseases']
            logger.info('Loaded chatbot model artifact from %s', self.artifact_path)
            return True
        except Exception as exc:
            logger.warning('Could not load chatbot artifact: %s', exc)
            return False

    def save_artifact_to_disk(self):
        if self.embedding_matrix is None or not self.diseases:
            return False

        try:
            self.artifact_path.parent.mkdir(parents=True, exist_ok=True)
            dump(
                {
                    'embedding_model_name': self.embedding_model_name,
                    'embedding_matrix': self.embedding_matrix,
                    'mode': self.mode,
                    'diseases': self.diseases,
                },
                self.artifact_path,
            )
            return True
        except Exception as exc:
            logger.warning('Could not save chatbot artifact: %s', exc)
            return False

    def train_or_update(self, db: Session, persist: bool = True):
        """Huấn luyện mô hình embedding dựa trên dữ liệu bệnh từ database"""
        db_diseases = db.query(Disease).all()
        if not db_diseases:
            return
            
        self.diseases = []
        corpus = []
        for d in db_diseases:
            self.diseases.append(self._serialize_disease(d))
            corpus.append(self._build_training_text(d))

        if corpus:
            self.mode = 'embedding'
            self.embedding_matrix = self._encode_texts(corpus)
            if persist:
                self.save_artifact_to_disk()

    def diagnose_rule_based(self, user_text: str, threshold: float = 0.15):
        """Sử dụng embeddings hoặc TF-IDF tùy theo artifact đã tải"""
        if self.embedding_matrix is None or not self.diseases:
            return [], 0.0

        if self.mode == 'tfidf' and getattr(self, 'vectorizer', None) is not None:
            user_vec = self.vectorizer.transform([user_text.lower()])
        else:
            user_vec = self._encode_texts([user_text.lower()])
        similarities = np.dot(user_vec, self.embedding_matrix.T).flatten()
        
        if len(similarities) == 0:
            return [], 0.0
            
        top_k = min(3, len(self.diseases))
        top_indices = np.argsort(similarities)[-top_k:][::-1]
        
        top_diseases = []
        for idx in top_indices:
            if similarities[idx] >= threshold:
                top_diseases.append((self.diseases[idx], similarities[idx]))
                
        if top_diseases:
            return top_diseases, top_diseases[0][1]
            
        return [], similarities[np.argmax(similarities)]

    def diagnose_openai(self, user_text: str):
        """Fallback: Sử dụng OpenAI API để chẩn đoán"""
        if not openai.api_key or openai.api_key == "sk-placeholder":
            return "Tôi không thể nhận diện được triệu chứng này. Xin vui lòng mô tả chi tiết hơn (ví dụ: đau đầu, sổ mũi, khó tiêu).", 0.0
            
        try:
            response = openai.ChatCompletion.create(
                model="gpt-3.5-turbo",
                messages=[
                    {"role": "system", "content": "Bạn là một trợ lý y tế ảo. Dựa trên triệu chứng của người dùng, hãy đưa ra chẩn đoán dự đoán sơ bộ ngắn gọn và một lời khuyên nhỏ. Cảnh báo rằng đây không phải chẩn đoán y khoa chính thức."},
                    {"role": "user", "content": f"Triệu chứng của tôi là: {user_text}"}
                ],
                max_tokens=150,
                temperature=0.3
            )
            bot_reply = response.choices[0].message['content'].strip()
            return bot_reply, 1.0 
        except Exception as e:
            return f"Hệ thống OpenAI đang bảo trì. Vui lòng thử lại sau. (Lỗi: {str(e)})", 0.0

    def diagnose_gemini(self, user_text: str):
        """Fallback: Sử dụng Google Gemini API để chẩn đoán"""
        api_key = os.getenv("GEMINI_API_KEY", "")
        if not api_key or api_key == "placeholder":
            return "Tôi không thể nhận diện được triệu chứng này. (Gemini API chưa được cấu hình).", 0.0
            
        try:
            model = genai.GenerativeModel('gemini-flash-latest')
            prompt = f"Bạn là một trợ lý y tế ảo. Dựa trên triệu chứng của người dùng, hãy đưa ra chẩn đoán dự đoán sơ bộ ngắn gọn và một lời khuyên nhỏ. Cảnh báo rằng đây không phải chẩn đoán y khoa chính thức. Triệu chứng: {user_text}"
            response = model.generate_content(prompt)
            return response.text.strip(), 1.0
        except Exception as e:
            error_msg = str(e)
            if "429" in error_msg or "Quota exceeded" in error_msg:
                return "Bạn đang chat quá nhanh (Vượt giới hạn 5 tin nhắn/phút của gói Gemini miễn phí). Vui lòng đợi khoảng 30 giây rồi thử lại nhé!", 0.0
            return f"Hệ thống Gemini đang bảo trì. Vui lòng thử lại sau. (Lỗi: {error_msg})", 0.0

    def diagnose_anthropic(self, user_text: str):
        """Fallback: Sử dụng Anthropic Claude API để chẩn đoán"""
        if not self.anthropic_client:
            return "Tôi không thể nhận diện được triệu chứng này. (Anthropic API chưa được cấu hình).", 0.0
            
        try:
            message = self.anthropic_client.messages.create(
                model="claude-3-haiku-20240307",
                max_tokens=150,
                temperature=0.3,
                system="Bạn là một trợ lý y tế ảo. Dựa trên triệu chứng của người dùng, hãy đưa ra chẩn đoán dự đoán sơ bộ ngắn gọn và một lời khuyên nhỏ. Cảnh báo rằng đây không phải chẩn đoán y khoa chính thức.",
                messages=[
                    {"role": "user", "content": f"Triệu chứng của tôi là: {user_text}"}
                ]
            )
            return message.content[0].text.strip(), 1.0
        except Exception as e:
            return f"Hệ thống Claude đang bảo trì. Vui lòng thử lại sau. (Lỗi: {str(e)})", 0.0

    def get_diagnosis(self, user_text: str, db: Session):
        # Đảm bảo model đã được train với dữ liệu mới nhất
        if self.embedding_matrix is None or not self.diseases:
            if not self.load_artifact_from_disk():
                self.train_or_update(db)

        # 1. Rule-based / TF-IDF
        top_diseases, score = self.diagnose_rule_based(user_text)
        
        if top_diseases:
            best_disease = top_diseases[0][0]
            reply = f"Dựa trên triệu chứng của bạn, tôi dự đoán bạn có thể bị **{best_disease['name']}**.\n\n"
            reply += f"- **Thông tin**: {best_disease['description']}\n"
            
            if len(top_diseases) > 1:
                other_names = [d['name'] for d, s in top_diseases[1:]]
                reply += f"- **Các khả năng khác**: {', '.join(other_names)}\n"
            
            recommended_products = []
            if best_disease['recommended_drugs']:
                reply += f"- **Gợi ý sản phẩm**: Dựa trên phân tích, bạn có thể tham khảo các sản phẩm chứa `{best_disease['recommended_drugs']}`. Vui lòng tham khảo ý kiến bác sĩ trước khi sử dụng."
                
                # Fetch matching products from DB
                from sqlalchemy import or_
                from app import models
                drugs_list = [d.strip() for d in best_disease['recommended_drugs'].split(",") if d.strip()]
                if drugs_list:
                    conditions = []
                    for drug in drugs_list:
                        conditions.append(models.Product.name.ilike(f"%{drug}%"))
                    recommended_products = db.query(models.Product).filter(or_(*conditions)).all()
            
            return reply + MEDICAL_DISCLAIMER, score, recommended_products
            
        # 2. Fallback to LLM
        if self.llm_provider == "gemini":
            reply, llm_score = self.diagnose_gemini(user_text)
        elif self.llm_provider == "anthropic":
            reply, llm_score = self.diagnose_anthropic(user_text)
        else:
            reply, llm_score = self.diagnose_openai(user_text)
            
        return reply + MEDICAL_DISCLAIMER, llm_score, []

nlp_service = NLPService()
