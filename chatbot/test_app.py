import os
import tempfile

import pytest

os.environ["APP_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["ANTHROPIC_API_KEY"] = ""
import app as m  # noqa: E402


@pytest.fixture()
def client(tmp_path):
    m.DB_PATH = str(tmp_path / "t.db")
    m.init_db()
    with m.app.test_client() as c:
        yield c


def login(c, nick, role, code=""):
    return c.post("/login", data={"nickname": nick, "role": role, "code": code, "agree": "on"}, follow_redirects=True)


def test_home_ok(client):
    assert client.get("/").status_code == 200


def test_answer_has_source_and_date(client):
    t = client.get("/?q=ごみ袋はどこで買える?").get_data(as_text=True)
    assert "八王子市のごみ・資源物の出し方" in t and "2026-12-10" in t


def test_not_found(client):
    assert "公式情報が見つかりません" in client.get("/?q=天気は?").get_data(as_text=True)


def test_empty_question(client):
    assert "質問を入力してください" in client.get("/?q=%20").get_data(as_text=True)


def test_nan_is_not_a_topic(client):
    assert "公式情報が見つかりません" in client.get("/?q=nan").get_data(as_text=True)


def test_login_requires_terms(client):
    r = client.post("/login", data={"nickname": "a", "role": "newcomer"}, follow_redirects=True)
    assert "利用規約に同意してください" in r.get_data(as_text=True)


def test_staff_code_required(client):
    r = client.post("/login", data={"nickname": "s", "role": "staff", "code": "x", "agree": "on"}, follow_redirects=True)
    assert "コードが違います" in r.get_data(as_text=True)


def test_board_flow_and_notification(client):
    login(client, "newb", "newcomer")
    r = client.post("/board/new", data={"title": "ごみ袋", "body": "どこで買えますか"}, follow_redirects=True)
    assert "ごみ袋" in r.get_data(as_text=True)
    qid = 1
    assert client.post(f"/board/{qid}/answer", data={"body": "x"}).status_code == 403
    client.get("/logout")
    login(client, "resi", "resident")
    client.post(f"/board/{qid}/answer", data={"body": "スーパーで買えます"})
    client.get("/logout")
    login(client, "newb", "newcomer")
    assert "回答が付きました" in client.get("/notifications").get_data(as_text=True)


def test_rating_toggle_and_self_rating(client):
    login(client, "n2", "newcomer")
    client.post("/board/new", data={"title": "t", "body": "b"})
    client.get("/logout")
    login(client, "r2", "resident")
    client.post("/board/1/answer", data={"body": "a"})
    aid = 1
    client.post(f"/answer/{aid}/rate")
    assert "役に立った 0" in client.get("/board/1").get_data(as_text=True)
    client.get("/logout")
    login(client, "n2", "newcomer")
    client.post(f"/answer/{aid}/rate")
    assert "役に立った 1" in client.get("/board/1").get_data(as_text=True)
    client.post(f"/answer/{aid}/rate")
    assert "役に立った 0" in client.get("/board/1").get_data(as_text=True)


def test_admin_forbidden_for_non_staff(client):
    login(client, "n3", "newcomer")
    assert client.get("/admin").status_code == 403


def test_admin_update_article_history(client):
    login(client, "boss", "staff", m.STAFF_CODE)
    client.post("/admin/article/1", data={"kind": "rule", "topic": "ごみの分別", "keywords": "ごみ", "content": "新しい内容",
                                          "source": "出典", "updated": "2026-12-10", "note": "収集日を更新"})
    t = client.get("/info/1").get_data(as_text=True)
    assert "新しい内容" in t and "収集日を更新" in t


def test_admin_rejects_bad_date(client):
    login(client, "boss2", "staff", m.STAFF_CODE)
    r = client.post("/admin/article/1", data={"kind": "rule", "topic": "t", "keywords": "k", "content": "c",
                                              "source": "s", "updated": "2026/12/10"}, follow_redirects=True)
    assert "形式で入力" in r.get_data(as_text=True)


def test_coupon_period(client):
    login(client, "boss3", "staff", m.STAFF_CODE)
    client.post("/admin/coupon", data={"shop": "終了店", "title": "過去", "detail": "", "start_date": "2020-01-01", "end_date": "2020-12-31"})
    client.post("/admin/coupon", data={"shop": "掲載店", "title": "今", "detail": "", "start_date": "2020-01-01", "end_date": "2099-12-31"})
    t = client.get("/coupons").get_data(as_text=True)
    assert "掲載店" in t and "終了店" not in t


def test_coupon_bad_period(client):
    login(client, "boss4", "staff", m.STAFF_CODE)
    r = client.post("/admin/coupon", data={"shop": "x", "title": "y", "detail": "", "start_date": "2026-12-31", "end_date": "2026-01-01"}, follow_redirects=True)
    assert "開始日" in r.get_data(as_text=True)


def test_html_is_escaped(client):
    login(client, "xss", "newcomer")
    client.post("/board/new", data={"title": "<script>alert(1)</script>", "body": "b"})
    assert "<script>alert(1)</script>" not in client.get("/board").get_data(as_text=True)


def test_open_redirect_blocked(client):
    r = client.post("/login?next=//evil.example", data={"nickname": "o", "role": "newcomer", "agree": "on"})
    assert "evil.example" not in r.headers["Location"]


def test_chat_answers_with_source(client):
    r = client.post("/chat", data={"q": "ごみ袋はどこで買える?"}, follow_redirects=True)
    t = r.get_data(as_text=True)
    assert "青色" in t and "八王子市のごみ・資源物の出し方" in t


def test_chat_battery(client):
    t = client.post("/chat", data={"q": "モバイルバッテリーの捨て方は?"}, follow_redirects=True).get_data(as_text=True)
    assert "有害ごみ" in t


def test_chat_unknown(client):
    t = client.post("/chat", data={"q": "おすすめのラーメン屋は?"}, follow_redirects=True).get_data(as_text=True)
    assert "公式情報に記載がありません" in t and "掲示板で住民に質問する" in t


def test_chat_history_and_reset(client):
    client.post("/chat", data={"q": "粗大ごみ"})
    client.post("/chat", data={"q": "転入届"})
    t = client.get("/chat").get_data(as_text=True)
    assert "5kg" in t and "14日以内" in t
    client.post("/chat/reset")
    assert "5kg" not in client.get("/chat").get_data(as_text=True)


def test_chat_empty(client):
    t = client.post("/chat", data={"q": "  "}, follow_redirects=True).get_data(as_text=True)
    assert "質問を入力してください" in t


def test_update_notifies_viewers(client):
    login(client, "viewer", "newcomer")
    client.post("/chat", data={"q": "粗大ごみの出し方"})
    client.get("/logout")
    login(client, "boss5", "staff", m.STAFF_CODE)
    client.post("/admin/article/3", data={"kind": "rule", "topic": "粗大ごみ", "keywords": "粗大ごみ", "content": "新しい受付方法",
                                          "source": "出典", "updated": "2026-12-11", "note": "受付方法を更新"})
    client.get("/logout")
    login(client, "viewer", "newcomer")
    assert "粗大ごみ」が更新されました" in client.get("/notifications").get_data(as_text=True)


def test_report_and_hide(client):
    login(client, "asker", "newcomer")
    client.post("/board/new", data={"title": "ひどい投稿", "body": "x"})
    client.get("/logout")
    login(client, "reporter", "resident")
    client.post("/report/question/1", data={"reason": "不適切"})
    client.get("/logout")
    login(client, "boss6", "staff", m.STAFF_CODE)
    assert "ひどい投稿" in client.get("/admin").get_data(as_text=True)
    client.post("/admin/report/1", data={"action": "hide"})
    assert "ひどい投稿" not in client.get("/board").get_data(as_text=True)
    assert client.get("/board/1").status_code == 404
