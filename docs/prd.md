# PRD – Chatbot RAG Hỏi Đáp Tài Liệu Tiếng Việt cho Sinh Viên CTUT

## 1. Bối cảnh & Mục tiêu sản phẩm
Sinh viên Trường Đại học Kỹ thuật – Công nghệ Cần Thơ (CTUT) thường phải tìm thông tin quy chế học vụ, học phí, thủ tục hành chính và chương trình đào tạo rải rác qua nhiều văn bản PDF/DOCX và thông báo. Dự án xây dựng một chatbot RAG tiếng Việt trả lời **chỉ dựa trên tài liệu công khai của CTUT**, kèm **trích dẫn nguồn rõ ràng** (tên văn bản, Điều/Khoản, trang), kết hợp công cụ tính toán học vụ tất định trong phiên làm việc, hướng tới sản phẩm chạy trực tuyến cho portfolio và báo cáo thực nghiệm minh bạch.

## 2. Persona người dùng mục tiêu
1. **Tân sinh viên (Năm 1):** Chưa quen thuật ngữ tín chỉ, đăng ký học phần, quy trình xin xác nhận sinh viên hoặc lịch đóng học phí.
2. **Sinh viên năm giữa (Năm 2–3):** Cần tra cứu điều kiện cảnh báo học vụ, quy định học lại/cải thiện, hoặc ước tính điểm trung bình tích lũy (GPA) và kiểm tra điều kiện học bổng dựa trên số liệu tự nhập.
3. **Sinh viên năm cuối (Năm 4):** Cần tra nhanh điều kiện xét tốt nghiệp, chuẩn đầu ra, thủ tục bảo lưu/hoãn thi theo đúng khóa tuyển sinh của mình.

## 3. Phạm vi (MVP 12 tuần) & Non-Goals
- **Trong phạm vi:** Hỏi đáp quy chế đào tạo, học phí, thủ tục học vụ, chương trình đào tạo, học bổng (theo các văn bản công khai có trong `data/manifest.csv`); hỗ trợ câu hỏi nối tiếp theo phiên; công cụ tính GPA/học bổng tất định từ dữ liệu sinh viên tự nhập (chỉ khi quy tắc đã được đối chiếu từ `data/raw/`, nếu chưa có tài liệu thì ghi `"chưa có trong tài liệu"` và từ chối tính thay vì suy đoán); so sánh thực nghiệm Gemini API vs Ollama local.
- **Ngoài phạm vi (v1.0):** Đăng nhập/tra cứu điểm cá nhân trên cổng sinh viên CTUT, tài khoản người dùng dài hạn, ứng dụng di động gốc, xử lý ảnh chụp phức tạp, fine-tuning trọng số model.

## 4. 10 Use Cases cốt lõi
1. **Hỏi quy chế đào tạo có trích dẫn:** Sinh viên hỏi một quy định học vụ; hệ thống trả lời kèm tên văn bản, Điều/Khoản và liên kết nguồn.
2. **Hỏi thủ tục hành chính:** Sinh viên hỏi quy trình xin giấy xác nhận, bảo lưu, chuyển ngành; bot trả lời các bước theo tài liệu hiện hành (`effective=true`).
3. **Hỏi thông tin theo khóa tuyển sinh (`cohort`):** Sinh viên chọn khóa học để lọc tài liệu áp dụng đúng cho khóa đó.
4. **Hỏi đáp tiếng Việt không dấu hoặc viết tắt học vụ:** Sinh viên gõ `"hoc phi"` hoặc `"ĐKHP"`; hệ thống truy xuất đúng văn bản tương ứng.
5. **Hội thoại nhiều lượt theo ngữ cảnh phiên:** Sinh viên hỏi nối tiếp (`"còn học bổng thì sao?"`); hệ thống viết lại câu hỏi dựa trên lịch sử phiên in-memory.
6. **Tính GPA qua biểu mẫu riêng tư (`/tools/gpa`):** Sinh viên nhập điểm/tín chỉ vào `CalcForm`; dữ liệu đi thẳng tới hàm Python tất định, **không qua LLM**.
7. **Tính GPA hoặc kiểm tra điều kiện học bổng qua khung chat:** LLM trích tham số và gọi công cụ tính tất định qua function calling (tối đa 3 vòng), không tự làm toán số học.
8. **Từ chối tra cứu điểm cá nhân:** Sinh viên hỏi `"điểm học kỳ này của em là bao nhiêu"`; bot từ chối lịch sự, giải thích không truy cập dữ liệu cá nhân và gợi ý tự nhập điểm để tính.
9. **Từ chối câu hỏi ngoài phạm vi hoặc thiếu căn cứ:** Khi câu hỏi ngoài phạm vi CTUT hoặc điểm truy xuất dưới ngưỡng hiệu chỉnh, bot trả lời từ chối chuẩn (`REFUSAL_TEXT`), không bịa.
10. **Đối sánh thực nghiệm Gemini API vs Ollama local:** Chạy đánh giá hai mô hình trên cùng ngữ cảnh truy xuất ở tập `dev` (tách tiến trình trên máy 16 GB RAM CPU-only) để xuất bảng so sánh khách quan.

## 5. Yêu cầu Quyền riêng tư & An toàn dữ liệu
- **Không lưu trữ dữ liệu sinh viên nhập:** Điểm số, tín chỉ hoặc `tool_arguments` không bao giờ ghi vào log, file hay cơ sở dữ liệu (kể cả payload `input` khi API trả lỗi `422`).
- **Tách bạch 2 đường tính toán trên UI:**
  - Biểu mẫu (`CalcForm` → `/tools/*`): chỉ xử lý trên máy chủ của dự án và không qua LLM.
  - Khung chat (`/chat`): số liệu gõ vào chat có thể được gửi tới dịch vụ LLM bên thứ ba (Gemini) để xử lý; UI phải thông báo rõ sự thật này.
- **Hiển thị cảnh báo cố định:** Mọi màn hình luôn hiển thị *"Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường"* kèm đường dẫn nguồn.

## 6. Tiêu chí thành công (KPI)
> Tất cả các ngưỡng dưới đây là **mục tiêu tạm *(gợi ý cần kiểm chứng)*** và sẽ được hiệu chỉnh chính thức sau báo cáo Baseline cuối Sprint 3 trên tập `dev`. Tập `test` được niêm phong hoàn toàn cho tới đánh giá cuối cùng ở Sprint 6 (Task 17).

| Chỉ số | Mục tiêu tạm *(gợi ý cần kiểm chứng)* | Ghi chú đo lường |
|---|---|---|
| Gold set | ≥ 150 câu (≥ 40% câu thật, ≥ 20% ngoài phạm vi) | Chia `dev` (~70%) / `test` (~30%) + `beta`; câu mồi `questions_seed.txt` khóa ở `dev` |
| Retrieval Recall@5 | ≥ 85% *(gợi ý cần kiểm chứng)* | Đo bằng tham chiếu ổn định `(doc_id, Điều/Khoản hoặc quote)`, không phụ thuộc `chunk_id` |
| Faithfulness | ≥ 90% *(gợi ý cần kiểm chứng)* | Judge dùng model khác model sinh + chấm tay 40 mẫu kiểm độ lệch |
| Từ chối đúng ngoài phạm vi | ≥ 90% *(gợi ý cần kiểm chứng)* | Bao gồm nhóm câu hỏi tra điểm cá nhân |
| Công cụ GPA / Học bổng | 100% unit test khớp quy chế đã đối chiếu | Mục chưa có trong `data/raw/` ghi `"chưa có trong tài liệu"` và từ chối tính |
| Độ trễ trung bình (API) | < 6 giây *(gợi ý cần kiểm chứng)* | Đo trên cấu hình deploy thật; bản Ollama CPU đo riêng |
| Thử nghiệm Beta | ≥ 20 sinh viên, điểm hài lòng ≥ 4/5 *(gợi ý cần kiểm chứng)* | Kèm URL live, README, báo cáo so sánh và video demo 3–5 phút |
