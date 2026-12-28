import os
from datetime import datetime, timezone
from flask import Flask, jsonify, make_response, request

ALUNO_DIGITOS = os.getenv("ALUNO_ID", "7202")
IDENTIFICADOR = f"aluno-{ALUNO_DIGITOS}"
DEVICE_ID = f"device-{ALUNO_DIGITOS}-01"

app = Flask(__name__)

# Armazenamento em memoria apenas para demonstracao stateless de contrato HTTP/CRUD
ITENS = {
    1: {"id": 1, "nome": "Sensor Carga Frio", "status": "ativo", "aluno": IDENTIFICADOR}
}
EVENTOS_PROCESSADOS = set()
DLQ_EVENTOS = []
TELEMETRIA_RESUMO = {
    "eventos_recebidos": 0,
    "eventos_validos_processados": 0,
    "duplicados_ignorados": 0,
    "invalidos_dlq": 0,
    "soma_temp_c": 0.0,
    "media_temp_c": None,
    "alerta_ia_risco_medio": 0.0,
}


def resposta_json(payload, status_code=200):
    resp = make_response(jsonify(payload), status_code)
    resp.headers["X-Aluno-Id"] = IDENTIFICADOR
    resp.headers["X-Device-Id"] = DEVICE_ID
    return resp


@app.get("/health")
def health():
    return resposta_json(
        {
            "status": "ok",
            "aluno": IDENTIFICADOR,
            "device_id": DEVICE_ID,
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        200,
    )


@app.put("/items/<int:item_id>")
def atualizar_item(item_id):
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not body.get("nome"):
        return resposta_json(
            {
                "aluno": IDENTIFICADOR,
                "error": "Campo nome obrigatorio",
                "item_id": item_id,
            },
            400,
        )
    ITENS[item_id] = {
        "id": item_id,
        "nome": str(body["nome"]).strip(),
        "descricao": str(body.get("descricao", "")).strip(),
        "aluno": IDENTIFICADOR,
    }
    return resposta_json(ITENS[item_id], 200)


@app.post("/telemetria")
def receber_telemetria():
    body = request.get_json(silent=True)
    TELEMETRIA_RESUMO["eventos_recebidos"] += 1

    if (
        not isinstance(body, dict)
        or not isinstance(body.get("event_id"), str)
        or not body["event_id"].strip()
        or body.get("device_id") != DEVICE_ID
        or not isinstance(body.get("temperatura_c"), (int, float))
        or isinstance(body.get("temperatura_c"), bool)
        or not (-40.0 <= float(body["temperatura_c"]) <= 85.0)
    ):
        TELEMETRIA_RESUMO["invalidos_dlq"] += 1
        DLQ_EVENTOS.append(
            {
                "isolado_em": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "payload": body,
            }
        )
        return resposta_json(
            {
                "aluno": IDENTIFICADOR,
                "device_id": DEVICE_ID,
                "status": "isolado_dlq",
                "ack": True,
            },
            202,
        )

    event_id = body["event_id"].strip()
    if event_id in EVENTOS_PROCESSADOS:
        TELEMETRIA_RESUMO["duplicados_ignorados"] += 1
        return resposta_json(
            {
                "aluno": IDENTIFICADOR,
                "device_id": DEVICE_ID,
                "status": "duplicado_ignorado",
                "event_id": event_id,
                "ack": True,
            },
            200,
        )

    # Processamento antes do ACK
    temp = float(body["temperatura_c"])
    EVENTOS_PROCESSADOS.add(event_id)
    TELEMETRIA_RESUMO["eventos_validos_processados"] += 1
    TELEMETRIA_RESUMO["soma_temp_c"] = round(
        TELEMETRIA_RESUMO["soma_temp_c"] + temp, 4
    )
    TELEMETRIA_RESUMO["media_temp_c"] = round(
        TELEMETRIA_RESUMO["soma_temp_c"] / TELEMETRIA_RESUMO["eventos_validos_processados"],
        4,
    )
    # Score heuristico de IA (ex.: risco termico em cadeia de frio)
    TELEMETRIA_RESUMO["alerta_ia_risco_medio"] = round(
        min(1.0, max(0.0, (TELEMETRIA_RESUMO["media_temp_c"] - 2.0) / 25.0)), 4
    )

    return resposta_json(
        {
            "aluno": IDENTIFICADOR,
            "device_id": DEVICE_ID,
            "status": "processado",
            "event_id": event_id,
            "ack": True,
        },
        201,
    )


@app.get("/resumo")
def resumo():
    return resposta_json(
        {
            "aluno": IDENTIFICADOR,
            "device_id": DEVICE_ID,
            "resumo": {
                "eventos_recebidos": TELEMETRIA_RESUMO["eventos_recebidos"],
                "eventos_validos_processados": TELEMETRIA_RESUMO["eventos_validos_processados"],
                "duplicados_ignorados": TELEMETRIA_RESUMO["duplicados_ignorados"],
                "invalidos_dlq": TELEMETRIA_RESUMO["invalidos_dlq"],
                "media_temp_c": TELEMETRIA_RESUMO["media_temp_c"],
                "alerta_ia_risco_medio": TELEMETRIA_RESUMO["alerta_ia_risco_medio"],
                "dlq_tamanho": len(DLQ_EVENTOS),
                "dlq_eventos": DLQ_EVENTOS,
            },
        },
        200,
    )


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    app.run(host="0.0.0.0", port=port)
