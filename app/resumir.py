"""Resumo das transcrições com IA (qualquer API compatível com OpenAI).

Só o TEXTO da transcrição é enviado; o áudio nunca sai do PC.
A configuração (endereço, chave e modelo) fica no arquivo .env e é relida
a cada execução, então dá para trocar de provedor sem reiniciar.
"""
import json
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

PROMPT = """Você analisa transcrições automáticas de ligações de suporte técnico \
de {sistema}.
A transcrição tem erros: termos técnicos podem aparecer errados \
(ex.: "SPAD" = SPED, "essente" = CST, "com fins" = Cofins). Interprete pelo contexto \
e não invente informações que não estejam na ligação.

Seja direto: frases curtas, sem repetir a mesma informação em campos diferentes.

Responda APENAS com um JSON válido, sem texto antes ou depois, com estas chaves:
{
  "titulo": "título curto para o ticket, até 60 caracteres, sem nome de pessoa (ex.: 'Erro no SPED: CST de PIS/Cofins nos produtos')",
  "contato": "nome de quem ligou, ou null",
  "empresa": "empresa/cidade do cliente, ou null",
  "resumo": "1 frase curta sobre a ligação",
  "problema": "o que o cliente relatou, em 1 a 2 frases",
  "o_que_foi_feito": "passos executados, em tópicos curtos separados por '; '",
  "solucao": "como terminou: resolvido, parcialmente ou não resolvido, e por quê",
  "pendencias": "o que ficou para depois, ou null",
  "modulo": "área do sistema (ex.: Fiscal/SPED, Faturamento, Cadastro de produtos)",
  "status": "resolvido | parcial | pendente",
  "termos_duvidosos": ["termos que podem ter sido mal transcritos"]
}"""

CAMPOS = ["titulo", "contato", "empresa", "resumo", "problema", "o_que_foi_feito",
          "solucao", "pendencias", "modulo", "status", "termos_duvidosos"]


# ---------- configuração (.env) ----------

def ler_config() -> dict:
    cfg = {"IA_BASE_URL": "https://openrouter.ai/api/v1",
           "IA_API_KEY": "", "IA_MODELO": "google/gemma-4-26b-a4b-it:free",
           "IA_MODELO_RESERVA": "", "RETENCAO_HORAS": "24",
           "SISTEMA_SUPORTADO": "um sistema de gestão (ERP)"}
    env = RAIZ / ".env"
    if env.exists():
        for linha in env.read_text(encoding="utf-8").splitlines():
            linha = linha.strip()
            if linha and not linha.startswith("#") and "=" in linha:
                k, v = linha.split("=", 1)
                cfg[k.strip()] = v.strip().strip('"').strip("'")
    if not cfg["IA_API_KEY"]:                      # compatibilidade com o nome antigo
        cfg["IA_API_KEY"] = cfg.get("OPENROUTER_API_KEY", "")
    return cfg


def config_publica() -> dict:
    """O que a página pode ver. A chave NUNCA é enviada ao navegador."""
    c = ler_config()
    local = "localhost" in c["IA_BASE_URL"] or "127.0.0.1" in c["IA_BASE_URL"]
    host = re.sub(r"^https?://([^/]+).*$", r"\1", c["IA_BASE_URL"])
    return {"configurado": bool(c["IA_API_KEY"]) or local,
            "modelo": c["IA_MODELO"], "reserva": c["IA_MODELO_RESERVA"] or None,
            "servidor": host, "retencao_horas": _horas(c)}


def _horas(c: dict) -> float:
    try:
        return max(0.0, float(c.get("RETENCAO_HORAS") or 0))
    except ValueError:
        return 24.0


# ---------- chamada à API ----------

class ErroLimite(RuntimeError):  # (mantido por compatibilidade)
    """O provedor recusou por excesso de pedidos (HTTP 429) mesmo depois das novas tentativas."""


def _mensagem_erro(codigo: int, corpo: str, cfg: dict) -> str:
    """Transforma o erro da API numa frase que a pessoa entende."""
    texto, provedor = "", ""
    try:
        err = json.loads(corpo).get("error", {})
        texto = err.get("message") or ""
        provedor = (err.get("metadata") or {}).get("provider_name") or ""
    except Exception:
        texto = corpo[:200]
    de = f" ({provedor})" if provedor else ""
    dica = "" if cfg.get("IA_MODELO_RESERVA") else " Para evitar, configure um modelo reserva no .env."
    if codigo == 429:
        return f"IA congestionada{de}: muitos pedidos na versão gratuita.{dica}"
    if codigo in (500, 502, 503, 504):
        return f"IA fora do ar no momento{de}.{dica}"
    if codigo == 401:
        return "Chave da API inválida: confira IA_API_KEY no arquivo .env."
    if codigo == 402:
        return "Sem créditos na conta da API para este modelo."
    if codigo == 404:
        return f"Modelo não encontrado: confira IA_MODELO no .env ({cfg['IA_MODELO']})."
    return f"Erro HTTP {codigo}{de}: {texto or corpo[:200]}"


ESPERAS = [20, 40, 60, 90, 120]   # segundos entre tentativas quando o provedor recusa
ESFRIAR = 10 * 60                  # IA fora do ar: a fila espera isso antes de tentar de novo
MAX_RODADAS = 3                    # quantas vezes uma ligação é tentada de novo sozinha


class ErroTemporario(RuntimeError):
    """Problema do lado do provedor (congestionado, fora do ar, sem conexão):
    vale a pena tentar de novo mais tarde, sozinho."""


def prompt_resumo(cfg: dict) -> str:
    """O prompt fala do sistema que a equipe atende (SISTEMA_SUPORTADO no .env)."""
    return PROMPT.replace("{sistema}", cfg.get("SISTEMA_SUPORTADO") or "um sistema de gestão")


def chamar_ia(texto: str, cfg: dict, tentativas: int = 6,
              sistema: str | None = None, prefixo: str = "Transcrição:\n",
              info: dict | None = None) -> str:
    """Chama /chat/completions e devolve o texto da resposta.
    Se `info` for passado, recebe o modelo que de fato respondeu."""
    sistema = sistema or prompt_resumo(cfg)
    pedido = {
        "model": cfg["IA_MODELO"],
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": sistema},
            {"role": "user", "content": prefixo + texto},
        ],
    }
    # OpenRouter: se o modelo principal falhar, tenta o reserva automaticamente
    if cfg.get("IA_MODELO_RESERVA") and "openrouter.ai" in cfg["IA_BASE_URL"]:
        pedido["models"] = [cfg["IA_MODELO"], cfg["IA_MODELO_RESERVA"]]
    corpo = json.dumps(pedido).encode("utf-8")
    headers = {"Content-Type": "application/json",
               "X-Title": "Ferramenta de Ligacoes"}
    if cfg["IA_API_KEY"]:
        headers["Authorization"] = f"Bearer {cfg['IA_API_KEY']}"
    url = cfg["IA_BASE_URL"].rstrip("/") + "/chat/completions"

    for i in range(tentativas):
        req = urllib.request.Request(url, data=corpo, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                dados = json.loads(r.read().decode("utf-8"))
            if info is not None:
                info["modelo"] = dados.get("model") or cfg["IA_MODELO"]
            return dados["choices"][0]["message"]["content"] or ""
        except urllib.error.HTTPError as e:
            detalhe = e.read().decode("utf-8", "replace")
            # 429 = limite de requisições; 5xx = instabilidade do provedor
            if e.code in (429, 500, 502, 503, 504) and i < tentativas - 1:
                espera = int(e.headers.get("Retry-After") or 0) or ESPERAS[min(i, len(ESPERAS) - 1)]
                _msg(f"Provedor ocupado (HTTP {e.code}); tentativa {i + 2} de {tentativas} em {espera}s…")
                if _parar.wait(espera):            # "Parar" interrompe a espera
                    raise RuntimeError("Parado durante a espera.")
                continue
            erro = ErroTemporario if e.code in (429, 500, 502, 503, 504) else RuntimeError
            raise erro(_mensagem_erro(e.code, detalhe, cfg)) from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise ErroTemporario(f"Sem conexão com a IA ({getattr(e, 'reason', e)}).") from None
    raise RuntimeError("Sem resposta do provedor.")


def extrair_json(texto: str) -> dict:
    """Modelos às vezes cercam o JSON com ```json ... ```; pega só o objeto."""
    m = re.search(r"\{.*\}", texto, re.S)
    if not m:
        raise ValueError("a IA não devolveu JSON")
    dados = json.loads(m.group(0))
    return {k: dados.get(k) for k in CAMPOS}


# ---------- fila em segundo plano ----------

_lock = threading.Lock()
_fila: list[str] = []
_parar = threading.Event()
_rodadas: dict[str, int] = {}      # quantas vezes cada ligação já falhou por erro temporário
ESTADO = {"rodando": False, "mensagem": "", "arquivos": {}, "esfriando_ate": 0}


def ordem(nome: str):
    """cliente 2 vem antes de cliente 10 (ordem numérica, não alfabética)."""
    m = re.search(r"(\d+)", nome)
    return (int(m.group(1)) if m else 10**9, nome)


def _msg(t: str):
    ESTADO["mensagem"] = t


def caminho_resumo(pasta: Path, nome: str) -> Path:
    return pasta / (Path(nome).stem + ".json")


PAUSA_APOS_LIMITE = 60   # segundos de pausa antes da próxima ligação quando o provedor recusa
PAUSA_ENTRE = 3          # segundos entre requisições (o gratuito aceita 20 por minuto)


def _trabalhador(pasta_txt: Path, pasta_res: Path):
    pasta_res.mkdir(parents=True, exist_ok=True)
    primeiro = True
    while True:
        # IA fora do ar: espera esfriar antes de pegar a próxima
        espera = ESTADO["esfriando_ate"] - time.time()
        if espera > 0:
            hora = time.strftime("%H:%M", time.localtime(ESTADO["esfriando_ate"]))
            _msg(f"IA indisponível no momento; o resumo continua sozinho às {hora}.")
            if _parar.wait(espera):
                with _lock:
                    ESTADO["rodando"] = False
                _msg("Pausado.")
                return
            ESTADO["esfriando_ate"] = 0
            primeiro = True
        with _lock:                      # decidir parar e sair acontece junto, sem brecha
            if _parar.is_set() or not _fila:
                ESTADO["rodando"] = False
                _msg("Pausado." if _parar.is_set() else "")
                return
            nome = _fila.pop(0)
            ESTADO["arquivos"][nome] = {"status": "na fila"}
        if not primeiro and _parar.wait(PAUSA_ENTRE):
            with _lock:
                _fila.insert(0, nome)
            continue
        primeiro = False
        cfg = ler_config()               # relê o .env: dá pra trocar a chave sem reiniciar
        ESTADO["arquivos"][nome] = {"status": "resumindo"}
        _msg(f"Resumindo {Path(nome).stem}")
        inicio = time.time()
        try:
            txt = (pasta_txt / (Path(nome).stem + ".txt")).read_text(encoding="utf-8")
            info = {}
            bruto = chamar_ia(txt, cfg, info=info)
            try:
                dados = extrair_json(bruto)
            except Exception:
                dados = {k: None for k in CAMPOS}
                dados["resumo"] = bruto.strip()      # guarda o texto mesmo assim
            dados["_modelo"] = info.get("modelo", cfg["IA_MODELO"])
            destino = caminho_resumo(pasta_res, nome)
            tmp = destino.with_suffix(".tmp")
            tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(destino)
            ESTADO["arquivos"][nome] = {"status": "pronto", "tempo": time.time() - inicio}
            _rodadas.pop(nome, None)
        except ErroTemporario as e:
            if _parar.is_set():          # pausaram durante as tentativas: volta pra fila
                with _lock:
                    _fila.insert(0, nome)
                    ESTADO["arquivos"][nome] = {"status": "na fila"}
                continue
            _rodadas[nome] = _rodadas.get(nome, 0) + 1
            ESTADO["esfriando_ate"] = time.time() + ESFRIAR
            erro = {"status": "erro", "erro": str(e)}
            if _rodadas[nome] <= MAX_RODADAS:          # tenta de novo sozinha depois
                erro["tentar_em"] = ESTADO["esfriando_ate"]
            ESTADO["arquivos"][nome] = erro
        except Exception as e:
            if "Parado durante a espera" in str(e):
                with _lock:
                    _fila.insert(0, nome)
                    ESTADO["arquivos"][nome] = {"status": "na fila"}
                continue
            ESTADO["arquivos"][nome] = {"status": "erro", "erro": str(e)}


def apagar(pasta_res: Path, nome: str) -> bool:
    """Remove o resumo de uma ligação (para poder refazer)."""
    if nome in ocupados():
        raise RuntimeError("Essa ligação está sendo resumida agora; espere terminar.")
    arq = caminho_resumo(pasta_res, nome)
    ESTADO["arquivos"].pop(nome, None)
    if arq.exists():
        arq.unlink()
        return True
    return False


PROMPT_TITULOS = """Você cria títulos de tickets de suporte técnico de software.
Para cada ligação da lista, escreva um título curto: até 60 caracteres, \
sem nome de pessoa, dizendo o assunto principal (ex.: "Erro no SPED: CST de PIS/Cofins nos produtos").
Responda APENAS com um JSON no formato {"cliente 01": "título", "cliente 02": "título"}, \
usando exatamente os mesmos identificadores da lista."""

LOTE_TITULOS = 20   # ligações por requisição (economiza o limite diário)


def gerar_titulos(pasta_res: Path, nomes: list[str]) -> dict:
    """Cria títulos para resumos antigos, várias ligações por requisição.
    Usa só os campos do resumo já salvo; a transcrição não é reenviada."""
    if not config_publica()["configurado"]:
        raise RuntimeError("IA não configurada: crie o arquivo .env com a chave.")
    cfg = ler_config()
    faltando = {}
    for n in nomes:
        arq = caminho_resumo(pasta_res, n)
        if arq.exists():
            dados = json.loads(arq.read_text(encoding="utf-8"))
            if not dados.get("titulo"):
                faltando[Path(n).stem] = (arq, dados)
    gerados, erros = 0, []
    ids = list(faltando)
    for i in range(0, len(ids), LOTE_TITULOS):
        lote = ids[i:i + LOTE_TITULOS]
        lista = "\n".join(
            f"{k}: {faltando[k][1].get('problema') or ''} | {faltando[k][1].get('resumo') or ''}"
            for k in lote)
        try:
            resposta = chamar_ia(lista, cfg, sistema=PROMPT_TITULOS, prefixo="Ligações:\n")
            m = re.search(r"\{.*\}", resposta, re.S)
            titulos = json.loads(m.group(0)) if m else {}
        except Exception as e:
            erros.append(str(e))
            continue
        for k in lote:
            t = titulos.get(k)
            if isinstance(t, str) and t.strip():
                arq, dados = faltando[k]
                dados["titulo"] = t.strip()[:90]
                arq.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
                gerados += 1
    return {"gerados": gerados, "faltando": len(ids) - gerados, "erros": erros}


def marcar_feito(pasta_res: Path, nome: str, feito: bool) -> dict:
    """Marca/desmarca a ligação como já registrada no ticket (fica gravado no JSON)."""
    arq = caminho_resumo(pasta_res, nome)
    if not arq.exists():
        raise FileNotFoundError(nome)
    dados = json.loads(arq.read_text(encoding="utf-8"))
    if feito:
        dados["_feito"] = time.strftime("%d/%m/%Y %H:%M")
        dados["_feito_ts"] = time.time()          # usado pela limpeza automática
    else:
        dados.pop("_feito", None)
        dados.pop("_feito_ts", None)
    arq.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    return dados


def enfileirar(pasta_txt: Path, pasta_res: Path, nomes: list[str]) -> int:
    """Põe na fila as ligações já transcritas e ainda sem resumo. Se a fila já
    estiver andando, entram no fim dela. Devolve quantas entraram."""
    if not config_publica()["configurado"]:
        return 0
    with _lock:
        _parar.clear()
        ocupado = {n for n, a in ESTADO["arquivos"].items() if a.get("status") == "resumindo"}
        novos = [n for n in nomes if n not in _fila and n not in ocupado
                 and (pasta_txt / (Path(n).stem + ".txt")).exists()
                 and not caminho_resumo(pasta_res, n).exists()]
        for n in novos:
            _fila.append(n)
            ESTADO["arquivos"][n] = {"status": "na fila"}
        _fila.sort(key=ordem)            # sempre na ordem dos números
        comecar = bool(_fila) and not ESTADO["rodando"]
        if comecar:
            ESTADO["rodando"] = True
    if comecar:
        threading.Thread(target=_trabalhador, args=(pasta_txt, pasta_res), daemon=True).start()
    return len(novos)


def parar():
    _parar.set()


def status_de(nome: str) -> dict:
    with _lock:
        return dict(ESTADO["arquivos"].get(nome) or {})


def limpar_erro(nome: str, manual: bool = False):
    with _lock:
        if (ESTADO["arquivos"].get(nome) or {}).get("status") == "erro":
            ESTADO["arquivos"].pop(nome, None)
    if manual:                           # "Tentar de novo": tenta já, sem esperar esfriar
        _rodadas.pop(nome, None)
        ESTADO["esfriando_ate"] = 0


def prontas_pra_tentar_de_novo() -> list[str]:
    """Ligações com erro temporário cujo horário de tentar de novo já chegou."""
    agora = time.time()
    with _lock:
        return [n for n, a in ESTADO["arquivos"].items()
                if a.get("status") == "erro" and a.get("tentar_em") and a["tentar_em"] <= agora]


def ocupados() -> set[str]:
    """Nomes na fila ou em processamento agora (a limpeza não mexe neles)."""
    with _lock:
        nomes = set(_fila)
        nomes |= {n for n, a in ESTADO["arquivos"].items() if a.get("status") == "resumindo"}
    return nomes
