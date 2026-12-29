"""Etapa 2 — renomear os áudios para "cliente NN" em ordem cronológica.

Regras:
- A data/hora da ligação vem do nome do arquivo (padrão _AAAAMMDD_HHMM_);
  se não tiver, usa a data de modificação do arquivo.
- Arquivos com o mesmo conteúdo (hash SHA-256) são considerados repetidos,
  mesmo que tenham nomes diferentes.
- A numeração continua de onde parou, e o que já foi renomeado não duplica.
- Os arquivos de origem nunca são alterados: o resultado é uma cópia.
- Se o nome terminar com o número do ticket (6 dígitos separados por _, -, espaço
  ou #, ex.: ..._123456.mp3), ele vira parte do novo nome: "cliente 01 - 123456".
"""
import csv
import datetime as dt
import hashlib
import json
import re
import shutil
import threading
import time
from pathlib import Path

EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".opus", ".aac", ".wma", ".flac", ".mp4"}
PADRAO_DATA = re.compile(r"_(\d{8})_(\d{4})_")
ARQ_LISTA = "lista.json"
LOCK_LISTA = threading.Lock()   # renomear e limpeza mexem na mesma lista
# 6 dígitos no fim do nome, depois de um separador. O número de 10 dígitos que a
# central põe no fim do nome não casa, porque o separador tem que vir logo antes.
PADRAO_TICKET = re.compile(r"(?:^|[_\-\s#])(\d{6})$")
PADRAO_COPIA = re.compile(r"\s*\(\d+\)$")   # " (1)" do Windows em arquivos repetidos


def ticket_do_nome(p: Path) -> str | None:
    """Número do ticket no fim do nome do arquivo, ou None."""
    nome = PADRAO_COPIA.sub("", p.stem).strip()
    m = PADRAO_TICKET.search(nome)
    return m.group(1) if m else None


def eh_audio(p: Path) -> bool:
    return p.is_file() and p.suffix.lower() in EXTS


def hash_arquivo(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def data_ligacao(p: Path) -> dt.datetime:
    m = PADRAO_DATA.search(p.name)
    if m:
        try:
            return dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M")
        except ValueError:
            pass
    return dt.datetime.fromtimestamp(p.stat().st_mtime)


def carregar_lista(destino: Path) -> list[dict]:
    arq = destino / ARQ_LISTA
    if arq.exists():
        return json.loads(arq.read_text(encoding="utf-8"))
    return []


def salvar_lista(destino: Path, lista: list[dict]) -> None:
    tmp = destino / (ARQ_LISTA + ".tmp")        # troca atômica: a página nunca lê pela metade
    tmp.write_text(json.dumps(lista, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(destino / ARQ_LISTA)
    # cópia em CSV para abrir no Excel
    with open(destino / "lista_renomeados.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["novo nome", "ticket", "arquivo original", "data da ligacao"])
        for r in lista:
            w.writerow([r["novo"], r.get("ticket") or "", r["original"], r["data"]])


def renomear(origens: list[Path], destino: Path) -> dict:
    """Copia os áudios novos para `destino` como "cliente NN" e devolve um relatório."""
    with LOCK_LISTA:
        return _renomear(origens, destino)


def _renomear(origens: list[Path], destino: Path) -> dict:
    destino.mkdir(parents=True, exist_ok=True)
    lista = carregar_lista(destino)
    ja_existe = {r["hash"]: r["novo"] for r in lista}
    numeros = [int(m.group(1)) for r in lista
               if (m := re.match(r"cliente (\d+)", r["novo"]))]
    proximo = max(numeros, default=0) + 1

    novos, repetidos = [], []
    ordenados = sorted(origens, key=lambda p: (data_ligacao(p), len(p.name), p.name))
    for p in ordenados:
        h = hash_arquivo(p)
        if h in ja_existe:
            repetidos.append({"arquivo": p.name, "igual_a": ja_existe[h]})
            continue
        ticket = ticket_do_nome(p)
        sufixo = f" - {ticket}" if ticket else ""
        novo = f"cliente {proximo:02d}{sufixo}{p.suffix.lower()}"
        shutil.copy2(p, destino / novo)
        reg = {
            "novo": novo,
            "ticket": ticket,
            "importado_em": time.time(),
            "original": p.name,
            "data": data_ligacao(p).strftime("%d/%m/%Y %H:%M"),
            "tamanho": p.stat().st_size,
            "hash": h,
        }
        lista.append(reg)
        novos.append(reg)
        ja_existe[h] = novo
        proximo += 1

    salvar_lista(destino, lista)
    return {"novos": novos, "repetidos": repetidos, "total": len(lista)}
