# Support Call Summarizer (Resumo de Ligações de Suporte)

**Solte as gravações das ligações de suporte e receba o resumo pronto pro ticket.**
Transcrição local com Whisper + resumo estruturado com qualquer LLM, tudo automático e em ordem.

🇺🇸 [Read in English](README.md)

![Lista de ligações](docs/screenshot-lista.png)

## O problema

Quem trabalha com suporte passa boa parte do dia ouvindo ligações de novo e digitando no ticket o que aconteceu: o que o cliente relatou, o que foi feito, como terminou. É repetitivo, demorado, e a qualidade do registro depende do cansaço de quem escreve.

## O que a ferramenta faz

1. **Você solta os áudios** (ou aponta uma pasta).
2. **Renomeia e ordena** pela data da ligação no nome do arquivo e ignora repetidos (SHA-256). Se o nome terminar com os 6 dígitos do ticket, a ligação fica vinculada a ele.
3. **Transcreve localmente** com `faster-whisper` (large-v3, CPU, int8), com um vocabulário próprio para acertar os termos técnicos. **O áudio nunca sai do computador.**
4. **Resume com IA** em JSON estruturado: título, contato, problema, passos executados, solução, pendências, módulo, status e termos que podem ter sido mal transcritos.
5. **Uma lista com tudo:** copia o título ou o escopo formatado com um clique, ouve o áudio e marca como feito.

Transcrição e resumo rodam em **pipeline**: enquanto a ligação 2 é transcrita, a 1 já está sendo resumida.

![Resumo](docs/screenshot-resumo.png)

## Arquitetura

![Arquitetura](docs/arquitetura.png)

| Parte | Stack | Observações |
|---|---|---|
| Transcrição | faster-whisper (CTranslate2) | large-v3 em CPU com int8; filtro de voz (VAD); vocabulário no `initial_prompt` |
| Resumo | Qualquer API compatível com OpenAI | OpenRouter, OpenAI, Gemini, ou **Ollama para rodar 100% local** |
| Backend | Python, FastAPI, threads | Duas filas (transcrição e resumo) encadeadas por um pipeline; gravação atômica dos arquivos |
| Frontend | HTML/CSS/JS puro | Consulta adaptativa: rápida enquanto trabalha, lenta parada, pausada com a aba escondida |

### Detalhes de engenharia

- **Chamadas à IA resilientes:** novas tentativas com espera crescente em 429/5xx, respeita o `Retry-After` e tem modelo reserva opcional. Se o provedor cair, a fila **espera 10 minutos e continua sozinha**, em vez de dar erro em todas as ligações.
- **Saída estruturada:** o modelo precisa devolver JSON; blocos de código são aceitos e, se mesmo assim não der pra ler, o texto bruto é guardado, então nada se perde.
- **Aguenta reinício:** um vigia põe de volta na fila o que ficou pela metade, então dá pra fechar a ferramenta no meio.
- **Ordem garantida:** as duas filas seguem a ordem numérica (a 2 antes da 10), inclusive nas novas tentativas.
- **Privacidade:** o áudio fica no PC e só o texto vai pra IA (ou nada vai, com Ollama). A chave da API fica só no `.env` e nunca vai pro navegador. As ligações marcadas como feitas são apagadas depois de um tempo configurável.
- **Custo:** cerca de **US$ 0,0004 por ligação** com o Gemma 4 pago, ou zero com a versão gratuita ou com Ollama.

## Como rodar (Windows)

1. Baixe o repositório e dê dois cliques em **`INICIAR.bat`**. Na primeira vez ele instala o Python 3.12 se faltar (via winget), cria o ambiente e instala as dependências. O modelo do Whisper (~3 GB) é baixado uma vez só.
2. O navegador abre em `http://127.0.0.1:8765`. O servidor só aceita conexões do próprio PC.
3. Pro resumo, copie `.env.example` para `.env` e preencha `IA_API_KEY`.

Linux/macOS: `python -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python -m app.main`

### Adaptando pra sua equipe

- `.env` → `SISTEMA_SUPORTADO`: o sistema que a equipe atende (entra no prompt do resumo).
- `vocabulario.txt`: nomes de módulos, siglas e programas que os clientes falam. Melhora bastante a transcrição dos termos técnicos.
- `.env` → `IA_BASE_URL` / `IA_MODELO`: troca o provedor de IA sem mexer no código.

## Licença

MIT. Veja [LICENSE](LICENSE).

---

Feito por **Gabriel Pauluk Giaretta** · [LinkedIn](https://linkedin.com/in/gabriel-giaretta) · [GitHub](https://github.com/gabgiaretta)
