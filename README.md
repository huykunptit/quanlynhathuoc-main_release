# Hệ thống Nhà thuốc Trực tuyến tích hợp Chatbot Chẩn đoán Bệnh (QuantlyNhathuoc)

Dự án này là hệ thống nhà thuốc trực tuyến với kiến trúc 3 tầng, bao gồm cả Frontend (Next.js), Backend API (FastAPI) và Chatbot AI tự động chẩn đoán bệnh dựa trên triệu chứng (sentence embeddings đa ngôn ngữ + Cosine Similarity & Gemini/OpenAI/Anthropic Fallback).

## 1. Yêu cầu hệ thống (Prerequisites)
Để chạy dự án này, máy tính của bạn cần cài đặt:
- **Node.js** (v18 trở lên) & **npm**: Dành cho Frontend Next.js.
- **Python** (v3.9 trở lên): Dành cho Backend FastAPI.
- CSDL mặc định của dự án sử dụng **SQLite** (file `pharmacy.db` lưu trực tiếp), do đó bạn không cần phải cài đặt Docker hay PostgreSQL.

## 2. Các bước Cài đặt và Khởi chạy

### Bước 1: Khởi chạy Backend (FastAPI) & Nạp dữ liệu y khoa (Dataset)
Mở một tab terminal mới tại thư mục gốc và chạy các lệnh sau:

**Đối với Windows:**
```bash
cd backend
python -m venv venv
# PowerShell: dùng python của venv trực tiếp để tránh lỗi Execution Policy
venv\Scripts\python -m pip install -r requirements.txt

# Tạo CSDL, nạp dữ liệu mẫu, import diseases và cập nhật hình ảnh tự động
venv\Scripts\python seed.py

# Huấn luyện lại model chatbot từ dataset bệnh đã có (chạy khi cập nhật dữ liệu)
venv\Scripts\python train_chatbot_model.py

# Khởi chạy server API ở port 8001
venv\Scripts\python -m uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload
```

Nếu bạn muốn kích hoạt venv trong PowerShell, chạy thêm:
```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\venv\Scripts\Activate.ps1
```

Sau khi chạy, API sẽ hoạt động tại `http://localhost:8001`. Bạn có thể truy cập `http://localhost:8001/docs` để xem Swagger UI của API.

> Ghi chú: `seed.py` hiện đã tự động import dataset bệnh và train lại chatbot model. File `train_chatbot_model.py` cũng tự import dataset bệnh trước khi huấn luyện, nên bạn có thể chạy riêng file này để cập nhật model sau khi thay đổi dữ liệu. Lần train đầu tiên sẽ tải checkpoint embedding từ Hugging Face, nên có thể mất thêm thời gian.

### Bước 2: Khởi chạy Frontend (Next.js)
Mở thêm một tab terminal khác tại thư mục gốc và chạy:
```bash
cd frontend
npm install
npm run dev
```
Trang web sẽ hoạt động tại `http://localhost:3000`. Nếu bạn muốn cấu hình rõ ràng, tạo file `.env.local` ở frontend với `NEXT_PUBLIC_API_URL=http://localhost:8001`. Nếu không có file này, frontend vẫn tự dùng `http://localhost:8001` làm mặc định.

## 3. Các tính năng nổi bật & Cập nhật mới nhất

- **Chatbot AI (Multilingual Embedding Local Engine + LLM Fallback)**:
  - Tích hợp bộ dataset y khoa lớn gồm hơn **12,000 dòng dữ liệu** (`ViMedical_Disease` & `Symptom2Disease`), huấn luyện ra **631 bệnh** hiện có trong DB bằng `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`.
  - Phản hồi cực nhanh (< 0.1s) không qua mạng cho các bệnh thông thường.
  - Hỗ trợ fallback linh hoạt qua Gemini, OpenAI hoặc Anthropic khi gặp câu hỏi khó.
  - Đã khắc phục hoàn toàn lỗi rate-limit của Gemini và lỗi vòng đời bộ nhớ `DetachedInstanceError` của SQLAlchemy.
- **Live Search Preview**: Thanh tìm kiếm (Navbar) được nâng cấp với tính năng gọi API dạng debounce và dropdown hiển thị ngay các sản phẩm khớp với từ khóa trực quan (có kèm ảnh và giá).
- **Admin Dashboard riêng**: Khu quản trị có shell riêng với dashboard tổng quan, biểu đồ doanh thu/trạng thái đơn hàng, quản lý khách hàng, quản lý danh sách câu hỏi của khách, danh sách sản phẩm và đơn hàng có phân trang, tìm kiếm, sort, filter theo danh mục, xuất/import CSV.
- **Tài khoản mẫu**:
  - Email: `admin@example.com` | Pass: `admin123` (Tài khoản Admin)
  - Email: `user@example.com` | Pass: `user123` (Tài khoản User)

## 4. Kiến trúc & Công nghệ
- **Frontend**: React, Next.js 14, TailwindCSS, Lucide-React.
- **Backend**: Python FastAPI, SQLAlchemy ORM, Alembic (Migration), python-jose (JWT Auth), passlib (Bcrypt).
- **AI/NLP**: scikit-learn (TfidfVectorizer, cosine_similarity), Google Generative AI (Gemini).
- **Database**: SQLite (dễ dàng deploy và phát triển cục bộ).


