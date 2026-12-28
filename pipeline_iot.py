import json
import os
from datetime import datetime, timezone

ALUNO_DIGITOS = os.getenv("ALUNO_ID", "7202")
IDENTIFICADOR = f"aluno-{ALUNO_DIGITOS}"
DEVICE_ID = f"device-{ALUNO_DIGITOS}-01"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_INGESTAO = os.path.join(BASE_DIR, f"ingestao_{ALUNO_DIGITOS}.log")
LOG_PROCESSAMENTO = os.path.join(BASE_DIR, f"processamento_{ALUNO_DIGITOS}.log")
ARQUIVO_DLQ = os.path.join(BASE_DIR, f"dlq_{ALUNO_DIGITOS}.jsonl")
ARQUIVO_ESTADO = os.path.join(BASE_DIR, f"estado_final_{ALUNO_DIGITOS}.json")


def agora():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def escrever_log(caminho, msg):
    linha = f"[{agora()}] [{IDENTIFICADOR}] [{DEVICE_ID}] {msg}"
    with open(caminho, "a", encoding="utf-8") as f:
        f.write(linha + "\n")
    return linha


def estado_padrao():
    return {
        "aluno": IDENTIFICADOR,
        "device_id": DEVICE_ID,
        "processados": [],
        "total_recebidos": 0,
        "total_validos": 0,
        "duplicados_ignorados": 0,
        "invalidos_dlq": 0,
        "soma_temp_c": 0.0,
        "media_temp_c": None,
        "score_ia_risco": None,
    }


def carregar_estado():
    if not os.path.exists(ARQUIVO_ESTADO):
        return estado_padrao()
    with open(ARQUIVO_ESTADO, "r", encoding="utf-8") as f:
        return json.load(f)


def salvar_estado(st):
    with open(ARQUIVO_ESTADO, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=2)


def validar_evento(ev):
    if not isinstance(ev, dict):
        return False, "payload nao e dicionario"
    eid = ev.get("event_id")
    did = ev.get("device_id")
    temp = ev.get("temperatura_c")
    if not isinstance(eid, str) or not eid.strip():
        return False, "event_id ausente"
    if did != DEVICE_ID:
        return False, f"device_id invalido ({did})"
    if not isinstance(temp, (int, float)) or isinstance(temp, bool):
        return False, "temperatura_c nao numerica"
    if not (-40.0 <= float(temp) <= 85.0):
        return False, f"temperatura_c fora da faixa ({temp})"
    return True, "ok"


def processar_evento_com_ack(ev):
    st = carregar_estado()
    st["total_recebidos"] += 1
    escrever_log(
        LOG_INGESTAO,
        f"INGESTAO seq={st['total_recebidos']} payload={json.dumps(ev, ensure_ascii=False)}",
    )

    ok, motivo = validar_evento(ev)
    if not ok:
        st["invalidos_dlq"] += 1
        registro_dlq = {
            "timestamp": agora(),
            "aluno": IDENTIFICADOR,
            "device_id": DEVICE_ID,
            "motivo": motivo,
            "evento": ev,
        }
        with open(ARQUIVO_DLQ, "a", encoding="utf-8") as f:
            f.write(json.dumps(registro_dlq, ensure_ascii=False) + "\n")
        salvar_estado(st)
        escrever_log(
            LOG_PROCESSAMENTO,
            f"EVENTO_INVALIDO_DLQ motivo='{motivo}' invalidos_dlq={st['invalidos_dlq']} ACK=ENVIADO_APOS_ISOLAR",
        )
        return "dlq_ack"

    eid = ev["event_id"].strip()
    if eid in st["processados"]:
        st["duplicados_ignorados"] += 1
        salvar_estado(st)
        escrever_log(
            LOG_PROCESSAMENTO,
            f"EVENTO_DUPLICADO_IGNORADO event_id={eid} validos={st['total_validos']} duplicados={st['duplicados_ignorados']} ACK=ENVIADO_APOS_DEDUP",
        )
        return "duplicado_ack"

    # 1. Processa e persiste estado antes de emitir ACK
    temp = float(ev["temperatura_c"])
    st["processados"].append(eid)
    st["total_validos"] += 1
    st["soma_temp_c"] = round(st["soma_temp_c"] + temp, 4)
    st["media_temp_c"] = round(st["soma_temp_c"] / st["total_validos"], 4)
    st["score_ia_risco"] = round(min(1.0, max(0.0, (st["media_temp_c"] - 2.0) / 25.0)), 4)
    salvar_estado(st)

    # 2. ACK emitido somente apos persistencia do processamento
    escrever_log(
        LOG_PROCESSAMENTO,
        f"EVENTO_PROCESSADO event_id={eid} temp_c={temp} validos={st['total_validos']} media_c={st['media_temp_c']} score_ia={st['score_ia_risco']} ACK=ENVIADO_APOS_PROCESSAR",
    )
    return "processado_ack"


def executar_simulacao():
    for arq in (LOG_INGESTAO, LOG_PROCESSAMENTO, ARQUIVO_DLQ, ARQUIVO_ESTADO):
        if os.path.exists(arq):
            os.remove(arq)

    eventos = [
        {"event_id": "evt-7202-101", "device_id": DEVICE_ID, "temperatura_c": 18.0},
        {"event_id": "evt-7202-101", "device_id": DEVICE_ID, "temperatura_c": 18.0},  # duplicado
        {"event_id": "evt-7202-102", "device_id": DEVICE_ID, "temperatura_c": 140.0},  # invalido -> DLQ
        {"event_id": "evt-7202-103", "device_id": DEVICE_ID, "temperatura_c": 22.0},
    ]
    for ev in eventos:
        processar_evento_com_ack(ev)
    return carregar_estado()


if __name__ == "__main__":
    resultado = executar_simulacao()
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
