from app import IDENTIFICADOR, app


def test_aluno_id():
    assert IDENTIFICADOR == "aluno-7202"


def test_health():
    client = app.test_client()
    res = client.get("/health")
    assert res.status_code == 200
    assert res.headers.get("X-Aluno-Id") == "aluno-7202"


def test_put_invalido_retorna_400():
    client = app.test_client()
    res = client.put(
        "/items/1",
        json={"descricao": "sem campo nome"},
        headers={"X-Aluno-Id": "aluno-7202"},
    )
    assert res.status_code == 400
    assert res.get_json()["aluno"] == "aluno-7202"
