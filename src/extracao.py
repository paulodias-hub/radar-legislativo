"""
Etapa 2 — Extração da API de Dados Abertos da Câmara.

Baixa os dados da API e salva o JSON BRUTO em data/raw/<data>/, sem transformar nada.
Por quê? Se a transformação (Etapa 3) quebrar, não precisamos chamar a API de novo.

Como rodar (na pasta do projeto):
    C:\\venvs\\radar\\Scripts\\python.exe -m src.extracao --dias 7
"""
import argparse
import json
import time
from datetime import date, timedelta
from pathlib import Path

import requests

BASE = "https://dadosabertos.camara.leg.br/api/v2"
HEADERS = {"Accept": "application/json"}
PASTA_RAW = Path("data/raw")

# Só os tipos que mudam a lei (decisão da Etapa 1: corta > 95% do volume e do custo de IA)
TIPOS_PROPOSICAO = "PL,PLP,PEC,MPV,PDL"


# ---------------------------------------------------------------------------
# BLOCO 1 — Uma chamada à API que não desiste na primeira falha (retry + backoff)
# ---------------------------------------------------------------------------
def get_json(url, params=None, tentativas=5):
    """Faz um GET e devolve o JSON. Se falhar, espera e tenta de novo.

    Espera crescente (backoff): 2 s, 4 s, 8 s, 16 s... dá tempo à API de se recuperar.
    Erro 404 não adianta repetir (o recurso não existe) -> devolve None na hora.
    """
    for tentativa in range(1, tentativas + 1):
        try:
            resp = requests.get(url, params=params, headers=HEADERS, timeout=30)

            if resp.status_code == 404:
                return None                      # não existe: não insiste

            resp.raise_for_status()              # 500, 503... vira exceção -> cai no except
            return resp.json()                   # resposta vazia/não-JSON também vira exceção

        except (requests.RequestException, ValueError) as erro:
            espera = 2 ** tentativa
            print(f"   ! tentativa {tentativa}/{tentativas} falhou ({type(erro).__name__}); "
                  f"esperando {espera}s")
            time.sleep(espera)

    raise RuntimeError(f"API não respondeu após {tentativas} tentativas: {url}")


# ---------------------------------------------------------------------------
# BLOCO 2 — Paginação: segue o link 'next' até ele acabar
# ---------------------------------------------------------------------------
def buscar_todas_paginas(endpoint, params):
    """Junta os 'dados' de todas as páginas de um endpoint numa lista só."""
    url = f"{BASE}{endpoint}"
    params = {**params, "itens": 100}            # máximo que a API aceita por página
    todos = []
    pagina = 1

    while url:
        resposta = get_json(url, params)
        if resposta is None:
            break
        todos.extend(resposta["dados"])
        print(f"   página {pagina}: +{len(resposta['dados'])} (total {len(todos)})")

        # o link 'next' já traz todos os parâmetros -> a partir daqui não reenviamos params
        url = next((l["href"] for l in resposta["links"] if l["rel"] == "next"), None)
        params = None
        pagina += 1

    return todos


# ---------------------------------------------------------------------------
# BLOCO 3 — Salvar o JSON bruto em disco
# ---------------------------------------------------------------------------
def salvar_raw(nome, dados, dia_execucao):
    """Grava data/raw/AAAA-MM-DD/<nome>.json (UTF-8, acentos preservados)."""
    pasta = PASTA_RAW / dia_execucao.isoformat()
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / f"{nome}.json"
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
    print(f"   -> salvo {caminho} ({len(dados)} registros)")
    return caminho


# ---------------------------------------------------------------------------
# Extrações (hoje: proposições; próximas partes: deputados, partidos, votações, despesas)
# ---------------------------------------------------------------------------
def extrair_proposicoes(inicio, fim):
    print(f"\n[proposicoes] {inicio} a {fim} | tipos {TIPOS_PROPOSICAO}")
    return buscar_todas_paginas("/proposicoes", {
        "dataApresentacaoInicio": inicio.isoformat(),
        "dataApresentacaoFim": fim.isoformat(),
        "siglaTipo": TIPOS_PROPOSICAO,
        "ordem": "ASC",
        "ordenarPor": "id",
    })


def main():
    parser = argparse.ArgumentParser(description="Extração da API da Câmara")
    parser.add_argument("--dias", type=int, default=7, help="janela em dias até hoje (padrão 7)")
    args = parser.parse_args()

    hoje = date.today()
    inicio = hoje - timedelta(days=args.dias)

    proposicoes = extrair_proposicoes(inicio, hoje)
    salvar_raw("proposicoes", proposicoes, hoje)

    print("\nExtração concluída.")


if __name__ == "__main__":
    main()
