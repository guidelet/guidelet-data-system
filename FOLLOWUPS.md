# Việc cần theo dõi

- Trên Windows, `tests/common/test_pipeline_files.py::test_failed_atomic_replace_preserves_existing_manifest`
  thất bại vì tệp tạm của `atomic_json` có CRLF, còn test kỳ vọng LF. Test qua trên
  Linux. Xác định quy ước xuống dòng của tệp JSON ghi nguyên tử và xử lý trong PR riêng.
