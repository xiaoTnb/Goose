"""聊天附件 URL 生成的本地单元测试。"""


def test_视频公网地址编码中文文件名并保留签名(monkeypatch):
    from app.api import chat

    monkeypatch.setattr(chat, "_video_public_base_url", lambda: "https://media.example.test")
    monkeypatch.setattr(
        chat.signed,
        "sign_url",
        lambda _: "/uploads/chat/病鹅视频.mp4?t=123.signature",
    )

    url = chat._video_public_url("/uploads/chat/病鹅视频.mp4")

    assert url == "https://media.example.test/uploads/chat/%E7%97%85%E9%B9%85%E8%A7%86%E9%A2%91.mp4?t=123.signature"
