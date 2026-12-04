# PROMPTS

## Session — 2026-12-04 08:12 UTC

**1.**

````text
Chưa viết code vội.
Dự án: CLI tổng hợp file CSV quảng cáo ~1GB theo campaign_id (challenge FV-SEC001).
Stack: Python 3.11+, runtime chỉ dùng stdlib; dev dùng pytest + ruff.
Quy tắc: không để dead code hay code comment-out, có type hint, hàm nhỏ gọn.
Sau mỗi thay đổi phải chạy `ruff check` và `pytest`.
````

**2.**

````text
Đọc README.md. Chưa viết code vội. Hãy khảo sát file ad_data.csv mà không load
cả file vào memory: số dòng, số campaign_id khác nhau, kiểu xuống dòng (LF/CRLF),
số chữ số thập phân tối đa của spend, có dòng lỗi không, có dòng nào
conversions hoặc impressions bằng 0 không. Chỉ báo cáo kết quả, không code.
````

**3.**

````text
Đề xuất thiết kế cho bài này. Ràng buộc của tôi:
- Đọc file theo kiểu streaming, memory không được tăng theo kích thước file.
- Cộng spend bằng số nguyên cents để tránh sai số float khi cộng 26 triệu dòng.
- Tận dụng nhiều core bằng cách chia file thành các byte range, căn theo ký tự xuống dòng.
- Xếp hạng CTR/CPA: so sánh tỉ lệ chính xác, nếu bằng nhau thì xếp theo campaign_id tăng dần.
- CPA = null (để trống) khi conversions = 0 và loại khỏi bảng xếp hạng CPA.
- Dòng lỗi: bỏ qua, đếm số lượng, log vài dòng mẫu, tuyệt đối không crash.
Nếu thấy ràng buộc nào chưa hợp lý thì phản biện. Chưa code.
````

**4.**

````text
Triển khai theo plan đã chốt: models.py, reader.py (validate header + aggregate
theo byte range), engine.py (process pool + merge kết quả), report.py (xếp hạng
+ ghi CSV), cli.py.
````

**5.**

````text
Đã có 60 test. Không viết thêm test trùng lặp.
Hãy đối chiếu bộ test hiện tại với checklist sau, ca nào đã có thì ghi tên test,
ca nào còn thiếu thì mới bổ sung:
- Ví dụ trong README (kiểm tra cả giá trị CTR/CPA sau khi làm tròn)
- File CRLF, dòng trống, dòng cuối không có ký tự xuống dòng
- Thiếu cột, thừa cột, giá trị âm, giá trị không phải số, campaign_id rỗng
- File chỉ có header, file rỗng, file không tồn tại, cột bị đảo thứ tự, có BOM
- spend có 1 chữ số thập phân và không có phần thập phân
- Campaign có impressions = 0 hoặc conversions = 0
- Ranh giới chunk và kết quả song song giống hệt tuần tự
Cuối cùng in bảng: checklist → tên test tương ứng, và chạy lại pytest + ruff.
````

**6.**

````text
Đổi read_header: thay vì bắt buộc đúng thứ tự cột, hãy map vị trí cột theo tên
(vẫn báo lỗi nếu thiếu cột bắt buộc, bỏ qua cột thừa). Cập nhật test tương ứng.
````

**7.**

````text
hiệu năng và benchmark.
1. Profile hot loop với --workers 1 (dùng cProfile hoặc đo thời gian từng phần:
   đọc file, split dòng, parse số). Cho tôi biết phần nào tốn thời gian nhất.
   Nếu có cách tối ưu rõ ràng thì đề xuất kèm số liệu trước/sau, đừng tự sửa.
2. Đưa script đo thời gian và peak memory (cộng RSS của toàn bộ process tree)
   vào repo, ví dụ scripts/benchmark.py, để người chấm chạy lại được.
3. Chạy benchmark trên file 1GB với workers = 1, 2, 4, 8, 12, mỗi cấu hình 3 lần.
   Lưu log kèm thông tin máy (CPU, số core, RAM, phiên bản Python) vào benchmarks/.
````

**8.**

````text
1. Không áp dụng tối ưu regex. Giữ code hiện tại; README sẽ ghi lại kết quả
   profile và lý do không tối ưu.
2. Giữ mặc định --workers = os.cpu_count(). README khuyến nghị đặt --workers
   bằng số core vật lý, kèm bảng benchmark.
3. Liệt kê chính xác mọi quy tắc khiến một dòng bị loại (MalformedReason).
   Với những quy tắc mang tính nghiệp vụ, đề không yêu cầu (ví dụ clicks > impressions,
   kiểm tra ngày), hãy nói rõ chúng có làm thay đổi tổng hay không. Tôi muốn chỉ loại
   dòng sai định dạng (thiếu/thừa cột, không parse được số, số âm, campaign_id rỗng).
   Đề xuất thay đổi trước, chưa sửa.
````

**9.**

````text
Chốt như sau:
A. Đồng ý: bỏ INVALID_DATE và CLICKS_EXCEED_IMPRESSIONS cùng code liên quan.
   Header vẫn bắt buộc có cột date.
C1. Đồng ý: dòng có dấu " thì parse lại bằng csv.reader(strict=True). Chỉ loại
   khi ngoặc kép sai cú pháp. Field có xuống dòng bên trong vẫn không hỗ trợ, ghi rõ trong README.
C2. Giữ nguyên: spend nhiều hơn 2 chữ số thập phân vẫn bị loại, không làm tròn ngầm.
C3. Đồng ý: cắt khoảng trắng ở campaign_id, chỉ loại khi rỗng sau khi cắt.
Cột số: cắt khoảng trắng hai đầu cho nhất quán với campaign_id, vẫn loại dấu +.
   Chỉ cắt ở đường chậm (khi kiểm tra nhanh thất bại), không làm chậm dòng bình thường.

Nguyên tắc chung (ghi vào README): chỉ loại dòng không thể hiểu được một cách
không mơ hồ; không loại vì trông bất thường; không bao giờ tự sửa giá trị số.

Sau khi sửa: cập nhật test, chạy ruff + pytest, chạy lại trên file 1GB và xác nhận
output giống hệt trước khi sửa (so SHA-256). Đo lại thời gian với --workers 1 để
chắc chắn không bị chậm đi.
````

**10.**

````text
Đóng vai một senior reviewer khó tính, review toàn bộ repo: tính đúng đắn,
edge case, cách đặt tên, dead code. Liệt kê các vấn đề tìm được, chưa sửa
cho đến khi tôi đồng ý.
````

**11.**

````text
Chốt danh sách sửa:
- Sửa: 1, 2, 3, 6, kèm test tái hiện cho từng lỗi.
- 5: bỏ bảng [project] trong pyproject.toml, chỉ giữ cấu hình pytest/ruff.
  Repo không cần cài như một package.
- 7: dòng chỉ chứa khoảng trắng coi là dòng trống. Header có dấu phẩy thừa ở
  cuối thì báo lỗi rõ ràng (nói đúng nguyên nhân) rồi exit 1, không tự đoán.
  aggregate_range: ghi điều kiện start trong docstring.
- 9–13: đổi tên như đề xuất.
- 14–17: sửa tests; xoá hẳn test gọi PowerShell thay vì vá.
- 18: chặn --repeat < 1, speedup tính so với workers=1, ghi chú về launcher của venv.
- 19: xoá "README (1).md" và benchmark log cũ.
- Không làm 4 và 8 (8 sẽ ghi một dòng trong README).

Nguyên tắc: giữ code gọn. Mỗi lần sửa, nếu cách nào làm code dài thêm đáng kể
thì hỏi tôi trước.
Xong thì chạy ruff + pytest, chạy lại trên file 1GB và xác nhận output giống hệt
(so SHA-256), đo lại --workers 1. Cuối cùng báo số dòng code của package và
của tests trước và sau khi sửa.
````

**12.**

````text
Đồng ý: viết thẳng phép kiểm tra vào vòng lặp, _is_truncated chỉ dùng cho header.
Đo lại trên 3 triệu dòng để xác nhận, chạy ruff + pytest, so SHA-256 output trên file 1GB.
Sau đó commit các thay đổi, chia thành vài commit theo nhóm (bugfix, rename, tests,
scripts), message tiếng Anh theo kiểu Conventional Commits. Chưa push.
````

**13.**

````text
Viết README.md bằng tiếng Anh cho người chấm, gồm:
- Tổng quan, setup, cách chạy (cả Docker), thư viện (runtime chỉ dùng stdlib), cách chạy test.
- Kết quả: thời gian xử lý, peak memory, bảng benchmark, thông tin máy.
- Quyết định thiết kế: streaming + chia byte range; cents dạng số nguyên;
  xếp hạng bằng Fraction; vì sao không dùng pandas; kết quả profile và lý do
  không tối ưu bằng regex; khuyến nghị --workers = số core vật lý.
- Quy tắc loại dòng (bảng MalformedReason) và nguyên tắc: chỉ loại dòng không
  thể hiểu được một cách không mơ hồ, không tự sửa giá trị số.
- Lưu ý về kết quả: CTR làm tròn 4 chữ số gần như bằng nhau, thứ tự dựa trên
  giá trị chính xác; bảng mẫu trong đề ghi CPA của CMP023 là 20.00 nhưng giá trị đúng là 20.01.
- Giới hạn đã biết: field có xuống dòng trong ngoặc kép, spend > 2 chữ số thập phân,
  dòng > 1 MiB, CSV injection khi mở output bằng Excel.
Ngắn gọn, dùng bảng ở chỗ phù hợp. Thêm Dockerfile (python:3.12-slim, non-root user)
và kiểm tra lệnh docker build/run ghi trong README chạy đúng.

Tạo PROMPTS.md: trích nguyên văn mọi tin nhắn tôi đã gõ trong các phiên Claude Code
của dự án này (đọc từ file transcript trong ~/.claude/projects/), theo thứ tự thời gian,
đánh số. Không sửa chính tả, không tóm tắt, không thêm câu trả lời của AI.
Chỉ thêm tiêu đề cho từng phiên.
````
