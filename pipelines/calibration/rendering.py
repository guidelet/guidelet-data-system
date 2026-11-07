from __future__ import annotations

import json


def md_value(value: object) -> str:
    if value is None:
        return "không xác định"
    if isinstance(value, float):
        return repr(value)
    return str(value).replace("|", r"\|").replace("\n", " ")


def md_table(headers: list[str], rows: list[list]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    lines.extend(
        "| " + " | ".join(md_value(value) for value in row) + " |" for row in rows
    )
    return "\n".join(lines)


def matrix_table(matrix: list[list], labels: list[str]) -> str:
    return md_table(
        ["rater-a / rater-b", *labels],
        [[label, *row] for label, row in zip(labels, matrix, strict=True)],
    )


def render_markdown(report: dict) -> str:
    parameters = report["parameters"]
    sections = ["# Báo cáo đồng thuận", "## Tham số"]
    sections.append(
        md_table(
            ["Tham số", "Giá trị"],
            [
                [key, json.dumps(value, ensure_ascii=False)]
                for key, value in parameters.items()
            ],
        )
    )
    sections.extend(
        [
            "## Chỉ số chính",
            "Quyết định dùng kappa tuyến tính toàn tập ≥ 0,70; "
            "không dùng cận dưới CI. Nhãn cố định: 1, 2, 3, 4.",
            md_table(
                ["Tiêu chí", "n", "Kappa tuyến tính", "CI 95%", "Kết luận", "Lý do"],
                [
                    [
                        criterion,
                        result["n"],
                        result["linear_kappa"],
                        result["bootstrap"]["interval"],
                        result["decision"],
                        result["undefined_reason"] or "",
                    ]
                    for criterion, result in report["main"].items()
                ],
            ),
            "## Chỉ số phụ",
            md_table(
                [
                    "Tiêu chí",
                    "Kappa bậc hai",
                    "% trùng",
                    "% lệch ≤ 1",
                    "Bootstrap hợp lệ",
                    "Bootstrap bỏ",
                ],
                [
                    [
                        criterion,
                        result["quadratic_kappa"],
                        result["exact_pct"],
                        result["within_one_pct"],
                        result["bootstrap"]["valid"],
                        result["bootstrap"]["discarded"],
                    ]
                    for criterion, result in report["main"].items()
                ],
            ),
            "Bootstrap: 1.000 mẫu có hoàn lại theo bài, giữ cặp người chấm; "
            "CI phân vị 2,5–97,5. Bỏ mẫu có kỳ vọng bất đồng bằng 0. "
            "B1 chỉ dùng bài cả hai cùng cho điểm; dưới 20 bài không báo kappa/CI.",
            "## B1: N/A hay có điểm",
        ]
    )
    applicability = report["b1_applicability"]
    sections.append(
        f"n = {applicability['n']}; "
        f"% trùng = {md_value(applicability['agreement_pct'])}. "
        "Không áp ngưỡng đạt."
    )
    sections.append(matrix_table(applicability["matrix"], applicability["labels"]))
    sections.append("## Ma trận toàn tập")
    for criterion, result in report["main"].items():
        sections.extend(
            [
                f"### {criterion}",
                matrix_table(result["matrix"], ["1", "2", "3", "4"]),
            ]
        )

    sections.extend(
        [
            "## Theo ngôn ngữ",
            "Giữ nguyên giá trị language. Số bài dưới đây tính sau loại. "
            "Các kappa theo ngôn ngữ chỉ mô tả, không áp ngưỡng. "
            "Cờ bật khi % trùng thấp hơn toàn tập cùng tiêu chí hơn 15 điểm phần trăm.",
            md_table(
                ["language", "Số bài"],
                [
                    [group["language"], group["n_submissions"]]
                    for group in report["languages"]
                ],
            ),
        ]
    )
    for group in report["languages"]:
        sections.append(f"### {md_value(group['language'])}")
        sections.append(
            md_table(
                [
                    "Tiêu chí",
                    "n",
                    "% trùng",
                    "% lệch ≤ 1",
                    "Kappa tuyến tính",
                    "Cờ",
                    "Lý do",
                ],
                [
                    [
                        criterion,
                        result["n"],
                        result["exact_pct"],
                        result["within_one_pct"],
                        result["linear_kappa"],
                        "CẢNH BÁO" if result["warning"] else "",
                        result["kappa_reason"] or "",
                    ]
                    for criterion, result in group["criteria"].items()
                ],
            )
        )
        for criterion, result in group["criteria"].items():
            sections.extend(
                [
                    f"#### {criterion}",
                    matrix_table(result["matrix"], ["1", "2", "3", "4"]),
                ]
            )
    if "source_descriptives" in report:
        sections.append("## Mô tả theo nguồn dữ liệu")
        for group in report["source_descriptives"]:
            sections.append("### " + group["source"])
            sections.append(md_table(["Tiêu chí", "n", "% trùng", "Kappa tuyến tính", "Lý do"], [[key, r["n"], r["exact_pct"], r["linear_kappa"], r["kappa_reason"] or ""] for key, r in group["criteria"].items()]))
    if "question_agreement" in report:
        sections.append("## Đồng thuận từng câu hỏi checklist")
        sections.append("So câu trả lời có cấu trúc, không so văn bản lý do và dòng bằng chứng; chỉ tính cặp có đủ hai câu trả lời.")
        sections.append(md_table(["Câu hỏi", "n", "Cặp thiếu", "Trùng", "% trùng"], [[r["question"], r["n"], r["missing_pairs"], r["same"], r["agreement_pct"]] for r in report["question_agreement"]]))
    if "condition_agreement" in report:
        sections.append(render_condition_agreement(report["condition_agreement"]))
    return "\n\n".join(sections) + "\n"


def render_condition_agreement(rows):
    return "\n\n".join([
        "## Đồng thuận từng điều kiện (schema 3)",
        "Chỉ tính cặp có đủ schema 3. Trùng lựa chọn gồm cả hai không tick; tỷ lệ trên hợp lựa chọn chỉ tính ít nhất một người tick. Dòng chỉ so ở điều kiện cả hai cùng tick. Không dùng các tỷ lệ này thay kappa.",
        md_table(["Điều kiện", "n", "Cặp thiếu", "Cùng tick", "Chỉ A", "Chỉ B", "Cùng không tick", "% trùng", "% trên hợp lựa chọn"],
                 [[r["condition"], r["n"], r["missing_pairs"], r["both_selected"], r["only_a"], r["only_b"], r["neither"], r["agreement_pct"], r["selected_union_agreement_pct"]] for r in rows]),
        "### Dòng bằng chứng của điều kiện cùng tick",
        "Trùng chính xác = hai tập dòng bằng nhau. Jaccard = tổng số dòng giao / tổng số dòng hợp; hợp rỗng không tính tỷ lệ.",
        md_table(["Điều kiện", "n cùng tick", "% tập dòng bằng nhau", "% Jaccard dòng"],
                 [[r["condition"], r["line_n"], r["line_exact_agreement_pct"], r["line_jaccard_pct"]] for r in rows]),
    ])
