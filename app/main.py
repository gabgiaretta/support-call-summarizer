"""Ferramenta de Ligações — servidor web local.

Fluxo automático (pipeline.py): os áudios chegam (upload ou pasta), são renomeados
e entram sozinhos na fila de transcrição local; cada um que termina vai direto
pro resumo com IA (só o texto sai do PC). Tudo em ordem, sem clicar em nada.
Limpeza: ligações marcadas como feitas são apagadas RETENCAO_HORAS depois (padrão 24 h).
"""
import platform
import shutil
import sys
import threading
import uuid
import webbrowser
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import json
import time

from . import limpeza, pipeline, resumir, transcrever
from .renomear import EXTS, carregar_lista, eh_audio, renomear

VERSAO = "0.9.2"
RAIZ = Path(__file__).resolve().parent.parent      # pasta do projeto
STATIC = Path(__file__).resolve().parent / "static"
DADOS = RAIZ / "dados"                               # tudo que a ferramenta gera
ENTRADA = DADOS / "entrada"                          # uploads temporários
AUDIOS = DADOS / "audios"                            # cliente 01, cliente 02...
TRANSCRICOES = DADOS / "transcricoes"                # cliente 01.txt...
RESUMOS = DADOS / "resumos"                          # cliente 01.json...
PREFS = DADOS / "preferencias.json"                  # modelo de transcrição escolhido
HOST, PORTA = "127.0.0.1", 8765                      # só acessível neste PC

app = FastAPI(title="Ferramenta de Ligações", version=VERSAO)
pipeline.configurar(AUDIOS, TRANSCRICOES, RESUMOS, PREFS)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def pagina_inicial():
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def status():
    """Usado pela página para saber se o servidor está no ar (e pro diagnóstico)."""
    return {
        "ok": True,
        "versao": VERSAO,
        "python": sys.version.split()[0],
        "sistema": f"{platform.system()} {platform.release()}",
        "pasta_dados": str(DADOS),
        "retencao_horas": limpeza.horas_retencao(resumir.ler_config()),
    }


# ---------- Entrada: upload ou pasta → renomear → pipeline ----------

@app.post("/api/upload")
def upload(arquivos: list[UploadFile] = File(...)):
    """Recebe áudios arrastados na página, renomeia e descarta a cópia temporária."""
    temp = ENTRADA / uuid.uuid4().hex
    temp.mkdir(parents=True)
    try:
        salvos = []
        for a in arquivos:
            nome = Path(a.filename or "").name          # evita caminhos maliciosos
            if Path(nome).suffix.lower() not in EXTS:
                continue
            alvo = temp / nome
            n = 1
            while alvo.exists():                          # mesmo nome duas vezes
                alvo = temp / f"{Path(nome).stem} ({n}){Path(nome).suffix}"
                n += 1
            with open(alvo, "wb") as f:
                shutil.copyfileobj(a.file, f, 1 << 20)
            salvos.append(alvo)
        if not salvos:
            raise HTTPException(400, "Nenhum arquivo de áudio válido foi enviado.")
        r = renomear(salvos, AUDIOS)
        pipeline.acordar()               # já começa a transcrever
        return r
    finally:
        shutil.rmtree(temp, ignore_errors=True)


class PedidoPasta(BaseModel):
    caminho: str


@app.post("/api/importar-pasta")
def importar_pasta(pedido: PedidoPasta):
    """Lê os áudios direto de uma pasta do PC (sem copiar duas vezes)."""
    pasta = Path(pedido.caminho.strip().strip('"'))
    if not pasta.is_dir():
        raise HTTPException(400, f"Pasta não encontrada: {pasta}")
    origens = [p for p in pasta.iterdir() if eh_audio(p)]
    if not origens:
        raise HTTPException(400, "Nenhum arquivo de áudio nessa pasta.")
    r = renomear(origens, AUDIOS)
    pipeline.acordar()
    return r


# ---------- Lista única de ligações (tudo que a página precisa, numa chamada) ----------

def _nomes_audios() -> list[str]:
    return [r["novo"] for r in carregar_lista(AUDIOS)]


_cache_resumos: dict[str, tuple[int, dict]] = {}   # nome -> (mtime, dados): não relê à toa


def _ler_resumo(nome: str) -> dict | None:
    arq = resumir.caminho_resumo(RESUMOS, nome)
    try:
        mt = arq.stat().st_mtime_ns
    except FileNotFoundError:
        _cache_resumos.pop(nome, None)
        return None
    em_cache = _cache_resumos.get(nome)
    if em_cache and em_cache[0] == mt:
        return em_cache[1]
    try:
        dados = json.loads(arq.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    _cache_resumos[nome] = (mt, dados)
    return dados


def _feito_ts(d: dict) -> float | None:
    if d.get("_feito_ts"):
        return float(d["_feito_ts"])
    if d.get("_feito"):                               # marcados antes da v0.7.0
        import datetime as dt
        try:
            return dt.datetime.strptime(d["_feito"], "%d/%m/%Y %H:%M").timestamp()
        except ValueError:
            return time.time()
    return None


@app.get("/api/ligacoes")
def ligacoes():
    cfg_ia = resumir.config_publica()
    horas = cfg_ia["retencao_horas"]
    pausado = pipeline.pausado()
    itens = []
    for reg in carregar_lista(AUDIOS):
        n = reg["novo"]
        d = _ler_resumo(n)
        item = {"nome": n, "rotulo": Path(n).stem, "ticket": reg.get("ticket"),
                "data": reg.get("data"), "original": reg.get("original"),
                "progresso": 0, "erro": None, "fase": "resumo"}
        if d:
            ts = _feito_ts(d)
            item.update(etapa="pronto", titulo=d.get("titulo"), resumo=d.get("resumo"),
                        status=d.get("status"), feito=d.get("_feito"),
                        expira_em=(ts + horas * 3600) if (ts and horas) else None)
        elif transcrever.caminho_txt(TRANSCRICOES, n).exists():
            st = resumir.status_de(n)
            if st.get("status") == "resumindo":
                item["etapa"] = "resumindo"
            elif st.get("status") == "erro":
                item.update(etapa="erro", erro=st.get("erro") or "Erro no resumo.",
                            tentar_em=st.get("tentar_em"))
            elif not cfg_ia["configurado"]:
                item["etapa"] = "aguardando IA"
            else:
                item["etapa"] = "pausado" if pausado else "na fila"
        else:
            item["fase"] = "transcricao"
            st = transcrever.status_de(n)
            if st.get("status") == "transcrevendo":
                item.update(etapa="transcrevendo", progresso=st.get("progresso", 0))
            elif st.get("status") == "erro":
                item.update(etapa="erro", erro="Transcrição: " + (st.get("erro") or ""))
            else:
                item["etapa"] = "pausado" if pausado else "na fila"
        itens.append(item)
    carregando = (transcrever.ESTADO["mensagem"] or "").startswith("Carregando")
    return {
        "versao": VERSAO,
        "pausado": pausado,
        "ocupado": transcrever.ESTADO["rodando"] or resumir.ESTADO["rodando"],
        "aviso": transcrever.ESTADO["mensagem"] if carregando else
                 (resumir.ESTADO["mensagem"] if resumir.ESTADO["esfriando_ate"] > time.time() else ""),
        "modelo": pipeline.modelo(),
        "modelos": transcrever.MODELOS,
        "ia": cfg_ia,
        "itens": itens,
    }


@app.post("/api/pipeline/pausar")
def pausar():
    pipeline.pausar()
    return {"pausado": True}


@app.post("/api/pipeline/retomar")
def retomar():
    pipeline.retomar()
    return {"pausado": False}


class PedidoModelo(BaseModel):
    modelo: str


@app.post("/api/pipeline/modelo")
def trocar_modelo(pedido: PedidoModelo):
    """Vale para os próximos áudios (o que está no meio termina com o modelo atual)."""
    try:
        pipeline.definir_modelo(pedido.modelo)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"modelo": pedido.modelo}


@app.post("/api/ligacoes/{nome}/tentar")
def tentar_de_novo(nome: str):
    pipeline.tentar_de_novo(Path(nome).name)
    return {"ok": True}


@app.get("/api/audio/{nome}")
def ouvir_audio(nome: str):
    arq = AUDIOS / Path(nome).name
    if not arq.exists() or Path(nome).name not in _nomes_audios():
        raise HTTPException(404, "Áudio não encontrado.")
    return FileResponse(arq)


@app.get("/api/transcricao/{nome}", response_class=PlainTextResponse)
def ver_transcricao(nome: str):
    arq = transcrever.caminho_txt(TRANSCRICOES, Path(nome).name)
    if not arq.exists():
        raise HTTPException(404, "Transcrição ainda não existe.")
    return arq.read_text(encoding="utf-8")


# ---------- Resumo: títulos, refazer, feito ----------

@app.post("/api/resumo/titulos")
def gerar_titulos():
    """Gera títulos para resumos antigos (até 20 ligações por requisição)."""
    try:
        return resumir.gerar_titulos(RESUMOS, _nomes_audios())
    except RuntimeError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/resumo/{nome}")
def refazer_resumo(nome: str):
    """Apaga o resumo de uma ligação; o pipeline gera de novo na hora."""
    try:
        apagado = resumir.apagar(RESUMOS, Path(nome).name)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    pipeline.acordar()
    return {"apagado": apagado}


class PedidoFeito(BaseModel):
    feito: bool = True


@app.post("/api/resumo/{nome}/feito")
def marcar_feito(nome: str, pedido: PedidoFeito):
    """Marca a ligação como já registrada no ticket, para sair da lista."""
    try:
        return resumir.marcar_feito(RESUMOS, Path(nome).name, pedido.feito)
    except FileNotFoundError:
        raise HTTPException(404, "Resumo ainda não existe.")


@app.get("/api/resumo/{nome}")
def ver_resumo(nome: str):
    d = _ler_resumo(Path(nome).name)
    if d is None:
        raise HTTPException(404, "Resumo ainda não existe.")
    return d


# ---------- Limpeza automática ----------

INTERVALO_LIMPEZA = 15 * 60   # segundos entre uma verificação e outra


def rodar_limpeza() -> list[str]:
    horas = limpeza.horas_retencao(resumir.ler_config())
    ocupados = transcrever.ocupados() | resumir.ocupados()
    apagados = limpeza.limpar(AUDIOS, TRANSCRICOES, RESUMOS, horas, ocupados)
    if apagados:
        print(f"  Limpeza: {len(apagados)} ligação(ões) feitas há mais de {horas:g} h apagada(s).")
    return apagados


def _laco_limpeza():
    while True:
        try:
            rodar_limpeza()
        except Exception as e:      # a limpeza nunca derruba o servidor
            print(f"  Limpeza falhou: {e}")
        time.sleep(INTERVALO_LIMPEZA)


def _porta_ocupada() -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex((HOST, PORTA)) == 0


def iniciar():
    import uvicorn

    DADOS.mkdir(exist_ok=True)
    url = f"http://{HOST}:{PORTA}"
    if _porta_ocupada():
        print("\n  ATENÇÃO: a ferramenta JÁ está aberta em outra janela preta.")
        print("  Feche a outra janela (ela pode estar com uma versão antiga)")
        print("  e abra o INICIAR.bat de novo.\n")
        return
    print(f"\n  Ferramenta de Ligações v{VERSAO}")
    print(f"  Abrindo {url}  (feche esta janela para desligar)\n")
    threading.Thread(target=_laco_limpeza, daemon=True).start()
    pipeline.iniciar_vigia()            # continua o que ficou pela metade
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=HOST, port=PORTA, log_level="warning")


if __name__ == "__main__":
    iniciar()
