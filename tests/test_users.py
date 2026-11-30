"""Testes de usuário, autenticação JWT e proteção anti-IDOR."""

from app.core.security import verify_password
from app.main import app
from app.usuarios.dependencies import get_current_user
from app.usuarios.models import Usuario


def _payload_usuario(
    name: str = "Ana",
    email: str = "ana@example.com",
    password: str = "senha123",
    address: str = "Rua X, 10",
) -> dict[str, str]:
    return {
        "name": name,
        "email": email,
        "password": password,
        "address": address,
    }


def test_criar_usuario_salva_hash_bcrypt_e_nao_expoe_senha(client, db):
    resp = client.post("/users", json=_payload_usuario())

    assert resp.status_code == 201
    body = resp.json()
    assert set(body) == {"usuario_id", "name", "email", "address"}
    assert "password" not in body

    usuario_db = db.get(Usuario, body["usuario_id"])
    assert usuario_db is not None
    assert usuario_db.password != "senha123"
    assert verify_password("senha123", usuario_db.password)


def test_criar_usuario_sem_endereco_retorna_422(client):
    payload = _payload_usuario()
    payload.pop("address")
    assert client.post("/users", json=payload).status_code == 422


def test_criar_usuario_com_email_duplicado_retorna_409(client):
    assert client.post("/users", json=_payload_usuario()).status_code == 201
    assert client.post("/users", json=_payload_usuario(name="Outra")).status_code == 409


def test_atualizar_endereco_parcialmente(client):
    uid = client.post("/users", json=_payload_usuario()).json()["usuario_id"]

    resp = client.patch(f"/users/{uid}", json={"address": "Rua Y"})

    assert resp.status_code == 200
    assert resp.json()["address"] == "Rua Y"
    assert resp.json()["name"] == "Ana"


def test_apagar_usuario_sem_pedidos(client):
    # O conftest já cria 2 pedidos com user_id=1, então o 1º usuário tem pedidos;
    # apagamos o 2º, que não tem nenhum.
    client.post(
        "/users",
        json=_payload_usuario(
            name="Dono dos pedidos do conftest",
            email="dono@example.com",
            address="Rua Z",
        ),
    )
    uid = client.post(
        "/users",
        json=_payload_usuario(name="Ana", email="ana2@example.com", address="Rua X"),
    ).json()["usuario_id"]

    app.dependency_overrides[get_current_user] = lambda: Usuario(
        usuario_id=uid,
        name="Ana",
        email="ana2@example.com",
        password="hash",
        address="Rua X",
    )
    assert client.delete(f"/users/{uid}").status_code == 204
    assert client.get(f"/users/{uid}").status_code == 404


def test_apagar_usuario_com_pedidos_retorna_409(client):
    uid = client.post("/users", json=_payload_usuario()).json()["usuario_id"]
    client.post("/orders", json={"user_id": uid})

    assert client.delete(f"/users/{uid}").status_code == 409


def test_ler_usuario_logado_me(client):
    resp = client.get("/users/me")

    assert resp.status_code == 200
    assert resp.json()["usuario_id"] == 1
    assert resp.json()["name"] == "Usuário Teste"


def test_rotas_protegidas_sem_token_retornam_401(client):
    app.dependency_overrides.pop(get_current_user, None)

    assert client.get("/users/me").status_code == 401
    assert client.patch("/users/1", json={"address": "Rua Y"}).status_code == 401
    assert client.delete("/users/1").status_code == 401
    assert client.post("/orders", json={"user_id": 1}).status_code == 401
    assert (
        client.post(
            "/products",
            json={"name": "X", "price": 10, "stock": 1, "category_id": 1},
        ).status_code
        == 401
    )
    assert client.post("/categories", json={"name": "Nova"}).status_code == 401


def test_cadastro_usuario_nao_exige_autenticacao(client):
    app.dependency_overrides.pop(get_current_user, None)

    resp = client.post(
        "/users",
        json=_payload_usuario(
            name="Sem Token", email="aberto@example.com", address="Rua Aberta, 1"
        ),
    )
    assert resp.status_code == 201


def test_alterar_ou_apagar_outro_usuario_retorna_403(client):
    client.post(
        "/users",
        json=_payload_usuario(name="Usuario 1", email="u1@example.com", address="Rua 1"),
    )
    outro_id = client.post(
        "/users",
        json=_payload_usuario(name="Usuario 2", email="u2@example.com", address="Rua 2"),
    ).json()["usuario_id"]

    # current_user no conftest tem usuario_id=1, tentando alterar/apagar usuario_id=2
    assert client.patch(f"/users/{outro_id}", json={"address": "Hack"}).status_code == 403
    assert client.delete(f"/users/{outro_id}").status_code == 403


def test_login_retorna_jwt_valido_e_acessa_rota_protegida(client):
    app.dependency_overrides.pop(get_current_user, None)

    criado = client.post(
        "/users",
        json=_payload_usuario(
            name="Maria", email="maria@example.com", password="segredo123"
        ),
    )
    assert criado.status_code == 201

    login = client.post(
        "/auth/login",
        data={"username": "maria@example.com", "password": "segredo123"},
    )
    assert login.status_code == 200
    token_body = login.json()
    assert token_body["token_type"] == "bearer"
    assert token_body["access_token"]

    headers = {"Authorization": f"Bearer {token_body['access_token']}"}
    me = client.get("/users/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == "maria@example.com"
    assert me.json()["name"] == "Maria"


def test_login_com_senha_incorreta_ou_token_invalido_retorna_401(client):
    app.dependency_overrides.pop(get_current_user, None)

    client.post(
        "/users",
        json=_payload_usuario(email="joao@example.com", password="correta123"),
    )

    resp_login = client.post(
        "/auth/login",
        data={"username": "joao@example.com", "password": "errada123"},
    )
    assert resp_login.status_code == 401

    resp_token = client.get(
        "/users/me", headers={"Authorization": "Bearer token.invalido.aqui"}
    )
    assert resp_token.status_code == 401
