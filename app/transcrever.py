"""Transcrição local com faster-whisper, em segundo plano.

Uma única thread ("trabalhador") pega os áudios da fila, um de cada vez, na ordem.
Quando um termina, avisa o pipeline (ao_terminar) para ele ir pro resumo.
O modelo fica carregado na memória entre um lote e outro.
O texto só é gravado quando o áudio termina inteiro.
"""
import os
import threading
import time
from pathlib import Path

import av

# av 19 removeu o parâmetro metadata_errors que o faster-whisper ainda usa
_av_open_original = av.open
def _av_open(*a, **k):
    k.pop("metadata_errors", None)
    return _av_open_original(*a, **k)
av.open = _av_open

MODELOS = {
    "large-v3": "Máxima precisão (mais lento)",
    "large-v3-turbo": "Rápido e bom",
    "small": "Rascunho rápido (erra mais)",
}

# Ajuda o Whisper a acertar os termos técnicos do suporte. Edite o arquivo
# vocabulario.txt (na pasta do projeto) com os termos do sistema que você atende.
VOCABULARIO_PADRAO = (
    "Ligação de suporte técnico de software com um cliente. Termos comuns: "
    "nota fiscal, NF-e, NFC-e, XML, SEFAZ, rejeição, SPED, CST, PIS, Cofins, ICMS, "
    "CFOP, NCM, cadastro de produto, relatório, pedido, faturamento, acesso remoto."
)


def vocabulario() -> str:
    arq = Path(__file__).resolve().parent.parent / "vocabulario.txt"
    try:
        texto = " ".join(l.strip() for l in arq.read_text(encoding="utf-8").splitlines()
                         if l.strip() and not l.lstrip().startswith("#"))
        return texto or VOCABULARIO_PADRAO
    except OSError:
        return VOCABULARIO_PADRAO


_lock = threading.Lock()
_fila: list[str] = []
_parar = threading.Event()
_thread: threading.Thread | None = None
_modelo = None
_nome_modelo = None
_ao_terminar = None          # chamado com o nome do áudio quando termina (vai pro resumo)

ESTADO = {
    "rodando": False,
    "modelo": None,
    "mensagem": "",
    "arquivos": {},  # nome -> {status, progresso, duracao, tempo, erro}
}


def caminho_txt(pasta_txt: Path, nome_audio: str) -> Path:
    return pasta_txt / (Path(nome_audio).stem + ".txt")


def _carregar_modelo(nome: str):
    from faster_whisper import WhisperModel
    return WhisperModel(nome, device="cpu", compute_type="int8",
                        cpu_threads=os.cpu_count() or 4)


def _set(nome: str, **dados):
    with _lock:
        ESTADO["arquivos"].setdefault(nome, {}).update(dados)


def _transcrever_um(pasta_audios: Path, pasta_txt: Path, nome: str) -> bool:
    """Transcreve um áudio. Devolve False se foi interrompido no meio."""
    inicio = time.time()
    _set(nome, status="transcrevendo", progresso=0, erro=None)
    segs, info = _modelo.transcribe(
        str(pasta_audios / nome), language="pt", beam_size=5,
        initial_prompt=vocabulario(), vad_filter=True,
        condition_on_previous_text=False,
    )
    _set(nome, duracao=info.duration)
    linhas = []
    for s in segs:                       # os segmentos chegam aos poucos
        if _parar.is_set():
            _set(nome, status="na fila", progresso=0)
            return False
        m, sec = divmod(int(s.start), 60)
        linhas.append(f"[{m:02d}:{sec:02d}] {s.text.strip()}")
        _set(nome, progresso=min(99, round(100 * s.end / max(info.duration, 1))),
             tempo=time.time() - inicio)
    pasta_txt.mkdir(parents=True, exist_ok=True)
    destino = caminho_txt(pasta_txt, nome)
    tmp = destino.with_suffix(".tmp")
    tmp.write_text("\n".join(linhas), encoding="utf-8")
    tmp.replace(destino)                 # só "existe" quando termina inteiro
    _set(nome, status="pronto", progresso=100, tempo=time.time() - inicio)
    return True


def _trabalhador(pasta_audios: Path, pasta_txt: Path, modelo: str):
    global _modelo, _nome_modelo
    try:
        if _modelo is None or _nome_modelo != modelo:
            ESTADO["mensagem"] = f"Carregando o modelo de transcrição ({modelo})…"
            _modelo, _nome_modelo = None, None
            _modelo, _nome_modelo = _carregar_modelo(modelo), modelo
    except Exception as e:
        with _lock:
            for n in _fila:
                ESTADO["arquivos"][n] = {"status": "erro", "progresso": 0,
                                         "erro": f"Não consegui carregar o modelo: {e}"}
            _fila.clear()
            ESTADO["rodando"] = False
            ESTADO["mensagem"] = f"Erro ao carregar o modelo: {e}"
        return
    while True:
        with _lock:                      # decidir parar e sair acontece junto, sem brecha
            if _parar.is_set() or not _fila:
                ESTADO["rodando"] = False
                ESTADO["mensagem"] = "Pausado." if _parar.is_set() else ""
                return
            nome = _fila.pop(0)
            ESTADO["arquivos"][nome] = {"status": "transcrevendo", "progresso": 0}
        ESTADO["mensagem"] = f"Transcrevendo {Path(nome).stem}"
        try:
            terminou = _transcrever_um(pasta_audios, pasta_txt, nome)
        except Exception as e:           # um áudio com problema não derruba a fila
            _set(nome, status="erro", erro=str(e))
            continue
        if not terminou:                 # pausado no meio: volta pro começo da fila
            with _lock:
                _fila.insert(0, nome)
            continue
        if _ao_terminar:
            try:
                _ao_terminar(nome)
            except Exception as e:
                print(f"  Aviso: não consegui mandar {nome} pro resumo: {e}")


def enfileirar(pasta_audios: Path, pasta_txt: Path, nomes: list[str], modelo: str,
               ao_terminar=None) -> int:
    """Põe na fila (na ordem recebida) os áudios sem transcrição. Se a fila já estiver
    andando, os novos entram no fim dela. Devolve quantos entraram."""
    global _thread, _ao_terminar
    if modelo not in MODELOS:
        raise ValueError(f"Modelo desconhecido: {modelo}")
    _ao_terminar = ao_terminar
    with _lock:
        _parar.clear()
        ocupado = {n for n, a in ESTADO["arquivos"].items() if a.get("status") == "transcrevendo"}
        novos = [n for n in nomes if n not in _fila and n not in ocupado
                 and not caminho_txt(pasta_txt, n).exists()]
        for n in novos:
            _fila.append(n)
            ESTADO["arquivos"][n] = {"status": "na fila", "progresso": 0}
        from .resumir import ordem
        _fila.sort(key=ordem)            # sempre na ordem dos números
        comecar = bool(_fila) and not ESTADO["rodando"]
        if comecar:
            ESTADO.update(rodando=True, modelo=modelo)
    if comecar:
        _thread = threading.Thread(target=_trabalhador, daemon=True,
                                   args=(pasta_audios, pasta_txt, modelo))
        _thread.start()
    return len(novos)


def parar():
    """Pausa depois do trecho atual; o áudio interrompido volta pra fila."""
    _parar.set()


def status_de(nome: str) -> dict:
    with _lock:
        return dict(ESTADO["arquivos"].get(nome) or {})


def limpar_erro(nome: str):
    with _lock:
        if (ESTADO["arquivos"].get(nome) or {}).get("status") == "erro":
            ESTADO["arquivos"].pop(nome, None)


def ocupados() -> set[str]:
    """Nomes na fila ou em processamento agora (a limpeza não mexe neles)."""
    with _lock:
        nomes = set(_fila)
        nomes |= {n for n, a in ESTADO["arquivos"].items() if a.get("status") == "transcrevendo"}
    return nomes
