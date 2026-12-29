"""Limpeza automática: apaga as ligações já marcadas como feitas.

Uma ligação é apagada RETENCAO_HORAS (padrão 24; 0 desliga) depois de marcada
como feita: o áudio, a transcrição e o resumo, e ela sai da lista.json.
Ligações não marcadas como feitas nunca são apagadas.
"""
import datetime as dt
import json
import time
from pathlib import Path

from .renomear import LOCK_LISTA, carregar_lista, salvar_lista


def horas_retencao(cfg: dict) -> float:
    try:
        return max(0.0, float(cfg.get("RETENCAO_HORAS", "24") or 0))
    except ValueError:
        return 24.0


def feito_em(pasta_res: Path, nome: str) -> float | None:
    """Momento em que a ligação foi marcada como feita, ou None se não foi."""
    arq = pasta_res / (Path(nome).stem + ".json")
    try:
        dados = json.loads(arq.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if dados.get("_feito_ts"):
        return float(dados["_feito_ts"])
    if dados.get("_feito"):                       # marcados antes da versão 0.7.0
        try:
            return dt.datetime.strptime(dados["_feito"], "%d/%m/%Y %H:%M").timestamp()
        except ValueError:
            return time.time()
    return None


def expira_em(pasta_res: Path, nome: str, horas: float) -> float | None:
    if horas <= 0:
        return None
    feito = feito_em(pasta_res, nome)
    return None if feito is None else feito + horas * 3600


def _apagar(arq: Path) -> None:
    try:
        arq.unlink()
    except FileNotFoundError:
        pass


def limpar(pasta_audios: Path, pasta_txt: Path, pasta_res: Path,
           horas: float, ocupados: set[str]) -> list[str]:
    """Apaga as ligações feitas há mais de `horas`. `ocupados` = nomes em
    processamento agora, que ficam para a próxima rodada. Devolve os apagados."""
    if horas <= 0 or not pasta_audios.exists():
        return []
    agora = time.time()
    apagados = []
    with LOCK_LISTA:
        lista = carregar_lista(pasta_audios)
        ficam = []
        for reg in lista:
            nome = reg["novo"]
            expira = expira_em(pasta_res, nome, horas)
            if expira is None or agora < expira or nome in ocupados:
                ficam.append(reg)
                continue
            base = Path(nome).stem
            _apagar(pasta_audios / nome)
            _apagar(pasta_txt / f"{base}.txt")
            _apagar(pasta_txt / f"{base}.tmp")
            _apagar(pasta_res / f"{base}.json")
            apagados.append(nome)
        if apagados:
            salvar_lista(pasta_audios, ficam)
    return apagados
