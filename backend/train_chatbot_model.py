from pathlib import Path

from joblib import dump
from sqlalchemy.orm import Session
import torch
from transformers import AutoModel, AutoTokenizer

from app.database import SessionLocal
from app.models.disease import Disease
from import_diseases import main as import_diseases_main

ARTIFACT_PATH = Path(__file__).resolve().parent / 'app' / 'services' / 'artifacts' / 'chatbot_model.joblib'
EMBEDDING_MODEL_NAME = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'


def build_training_text(disease: Disease) -> str:
    parts = [
        disease.name,
        disease.description,
        disease.symptoms,
        disease.recommended_drugs,
    ]
    return ' '.join(part.strip() for part in parts if part and part.strip()).lower()


def serialize_disease(disease: Disease) -> dict:
    return {
        'id': disease.id,
        'name': disease.name,
        'description': disease.description,
        'symptoms': disease.symptoms,
        'recommended_drugs': disease.recommended_drugs,
    }


def mean_pooling(token_embeddings, attention_mask):
    input_mask_expanded = attention_mask.unsqueeze(-1).expand(token_embeddings.size()).float()
    return torch.sum(token_embeddings * input_mask_expanded, 1) / torch.clamp(input_mask_expanded.sum(1), min=1e-9)


def encode_texts(texts):
    tokenizer = AutoTokenizer.from_pretrained(EMBEDDING_MODEL_NAME)
    model = AutoModel.from_pretrained(EMBEDDING_MODEL_NAME)
    model.eval()

    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    model = model.to(device)

    encoded_input = tokenizer(
        texts,
        padding=True,
        truncation=True,
        max_length=256,
        return_tensors='pt',
    )
    encoded_input = {key: value.to(device) for key, value in encoded_input.items()}

    with torch.no_grad():
        model_output = model(**encoded_input)

    sentence_embeddings = mean_pooling(model_output.last_hidden_state, encoded_input['attention_mask'])
    sentence_embeddings = torch.nn.functional.normalize(sentence_embeddings, p=2, dim=1)
    return sentence_embeddings.cpu().numpy()


def train_and_save_model(db: Session | None = None) -> int:
    close_db = False
    if db is None:
        db = SessionLocal()
        close_db = True

    try:
        diseases = db.query(Disease).order_by(Disease.id.asc()).all()
        if not diseases:
            raise RuntimeError('Khong co du lieu benh de train model.')

        corpus = [build_training_text(disease) for disease in diseases]
        embedding_matrix = encode_texts(corpus)
        artifact = {
            'embedding_model_name': EMBEDDING_MODEL_NAME,
            'embedding_matrix': embedding_matrix,
            'diseases': [serialize_disease(disease) for disease in diseases],
        }

        ARTIFACT_PATH.parent.mkdir(parents=True, exist_ok=True)
        dump(artifact, ARTIFACT_PATH)

        print(f'Trained chatbot model with {len(diseases)} diseases')
        print(f'Saved artifact to: {ARTIFACT_PATH}')
        return len(diseases)
    finally:
        if close_db:
            db.close()


def main():
    print('=== Bat dau import diseases truoc khi train ===')
    import_diseases_main()
    print('\n=== Bat dau train chatbot model ===')
    train_and_save_model()


if __name__ == '__main__':
    main()
