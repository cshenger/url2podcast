from utils.text_split import split_text


def test_split_text_respects_limit_and_preserves_content():
    text = "\n\n".join(f"第{i}段：" + "内容" * 30 for i in range(20))
    chunks = split_text(text, max_chars=180)
    assert len(chunks) > 1
    assert all(0 < len(chunk) <= 180 for chunk in chunks)
    assert "".join(chunks).replace(" ", "").replace("\n", "") == text.replace(" ", "").replace("\n", "")


def test_split_text_handles_long_unbroken_text():
    chunks = split_text("长" * 50, max_chars=20)
    assert "".join(chunks) == "长" * 50
    assert all(len(chunk) <= 20 for chunk in chunks)
