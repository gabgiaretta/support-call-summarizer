"""Pipeline automático: renomear → transcrever → resumir, em ordem, sem clicar em nada.

- Assim que os áudios chegam (upload ou pasta), `acordar()` põe na fila de
  transcrição tudo que ainda não foi transcrito, na ordem cliente 01, 02, 03...
- Cada áudio que termina de transcrever vai direto pra fila de resumo. Como o
  resumo roda na internet e a transcrição no processador, os dois andam ao mesmo
  tempo: enquanto o cliente 02 é transcrito, o cliente 01 já está sendo resumido.
- Um vigia acorda o pipeline a cada 30 s. Assim, se a ferramenta foi fechada no
  meio, ou se a chave da IA foi configurada depois, tudo continua sozinho.
- Se a IA estiver fora do ar ou congestionada, a fila espera 10 min e tenta
  de novo sozinha (até 3 vezes por ligação). Outros erros (chave inválida,
  áudio corrompido) esperam o botão "Tentar de novo".
"""
import json
import threading
import time
from pathlib import Path

from . import resumir, transcrever
from .renomear import carregar_lista

MODELO_PADRAO = "large-v3"
INTERVALO_VIGIA = 30   # segundos

_pastas: dict[str, Path] = {}
_pausado = False
_lock = threading.Lock()


def configurar(audios: Path, txt: Path, res: Path, prefs: Path):
    _pastas.update(audios=audios, txt=txt, res=res, prefs=prefs)


# ---------- preferências (modelo de transcrição) ----------

def _ler_prefs() -> dict:
    try:
        return json.loads(_pastas["prefs"].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def modelo() -> str:
    m = _ler_prefs().get("modelo")
    return m if m in transcrever.MODELOS else MODELO_PADRAO


def definir_modelo(m: str):
    if m not in transcrever.MODELOS:
        raise ValueError(f"Modelo desconhecido: {m}")
    prefs = _ler_prefs()
    prefs["modelo"] = m
    _pastas["prefs"].parent.mkdir(parents=True, exist_ok=True)
    _pastas["prefs"].write_text(json.dumps(prefs, indent=2), encoding="utf-8")


# ---------- controle ----------

def pausado() -> bool:
    return _pausado


def _nomes() -> list[str]:
    return [r["novo"] for r in carregar_lista(_pastas["audios"])]


def _transcrito(nome: str):
    """Chamado pela transcrição quando um áudio termina: manda pro resumo na hora."""
    if not _pausado:
        resumir.enfileirar(_pastas["txt"], _pastas["res"], [nome])


def acordar():
    """Põe na fila tudo que falta fazer. Pode ser chamado à vontade: o que já
    está na fila ou pronto é ignorado."""
    if _pausado or not _pastas:
        return
    with _lock:
        nomes = _nomes()
        txt, res = _pastas["txt"], _pastas["res"]
        falta_transcrever = [
            n for n in nomes
            if not transcrever.caminho_txt(txt, n).exists()
            and transcrever.status_de(n).get("status") != "erro"]
        if falta_transcrever:
            transcrever.enfileirar(_pastas["audios"], txt, falta_transcrever, modelo(),
                                   ao_terminar=_transcrito)
        for n in resumir.prontas_pra_tentar_de_novo():   # IA voltou? tenta de novo sozinha
            resumir.limpar_erro(n)
        falta_resumir = [
            n for n in nomes
            if transcrever.caminho_txt(txt, n).exists()
            and not resumir.caminho_resumo(res, n).exists()
            and resumir.status_de(n).get("status") != "erro"]
        if falta_resumir:
            resumir.enfileirar(txt, res, falta_resumir)


def pausar():
    global _pausado
    _pausado = True
    transcrever.parar()
    resumir.parar()


def retomar():
    global _pausado
    _pausado = False
    acordar()


def tentar_de_novo(nome: str):
    transcrever.limpar_erro(nome)
    resumir.limpar_erro(nome, manual=True)
    acordar()


def _vigia():
    while True:
        try:
            acordar()
        except Exception as e:      # o vigia nunca derruba o servidor
            print(f"  Pipeline: {e}")
        time.sleep(INTERVALO_VIGIA)


def iniciar_vigia():
    threading.Thread(target=_vigia, daemon=True).start()
