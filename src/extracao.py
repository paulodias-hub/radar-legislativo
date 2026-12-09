"""
Etapa 2 — Extração da API de Dados Abertos da Câmara.

Baixa os dados da API e salva o JSON BRUTO em data/raw/<data>/, sem transformar nada.
Por quê? Se a transformação (Etapa 3) quebrar, não precisamos chamar a API de novo.

Como rodar (de qualquer pasta):
    D:\\venvs\\radar\\Scripts\\python.exe src\\extracao.py --dias 7
"""
import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path

import requests

BASE = "https://dadosabertos.camara.leg.br/api/v2"
HEADERS = {"Accept": "application/json"}
# Caminho a partir do próprio ficheiro (src/ -> raiz do projeto), e não da pasta onde o terminal está.
# Assim o script grava sempre em <projeto>/data/raw, rode de onde rodar.
RAIZ_PROJETO = Path(__file__).resolve().parent.parent
PASTA_RAW = RAIZ_PROJETO / "data" / "raw"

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
def buscar_todas_paginas(endpoint, params, silencioso=False):
    """Junta os 'dados' de todas as páginas de um endpoint numa lista só.
    silencioso=True não imprime cada página (útil quando são centenas de chamadas, como despesas)."""
    url = f"{BASE}{endpoint}"
    params = {**params, "itens": 100}            # máximo que a API aceita por página
    todos = []
    pagina = 1

    while url:
        resposta = get_json(url, params)
        if resposta is None:
            break
        todos.extend(resposta["dados"])
        if not silencioso:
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
    print(f"   -> salvo {caminho.relative_to(RAIZ_PROJETO)} ({len(dados)} registros)")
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


def extrair_deputados():
    """Dimensão: deputados em exercício (~513). Não depende de data."""
    print("\n[deputados] em exercício")
    return buscar_todas_paginas("/deputados", {"ordem": "ASC", "ordenarPor": "nome"})


def extrair_partidos():
    """Dimensão: partidos com representação atual."""
    print("\n[partidos]")
    return buscar_todas_paginas("/partidos", {"ordem": "ASC", "ordenarPor": "sigla"})


def extrair_votacoes(inicio, fim):
    """Fato: todas as votações (Plenário + comissões) na janela."""
    print(f"\n[votacoes] {inicio} a {fim}")
    return buscar_todas_paginas("/votacoes", {
        "dataInicio": inicio.isoformat(),
        "dataFim": fim.isoformat(),
        "ordem": "ASC",
        "ordenarPor": "dataHoraRegistro",
    })


def extrair_votos(votacoes):
    """Fato: voto de cada deputado. Só votações do PLENÁRIO (onde há votação nominal).

    Uma chamada por votação -> é o passo mais lento. Votação simbólica devolve lista vazia
    (guardamos só as que têm votos). Votação que dá 404 é pulada pelo get_json (devolve None).
    """
    plenario = [v["id"] for v in votacoes if v.get("siglaOrgao") == "PLEN"]
    print(f"\n[votos] {len(plenario)} votações de Plenário para consultar")
    resultado = []
    for i, id_votacao in enumerate(plenario, start=1):
        resposta = get_json(f"{BASE}/votacoes/{id_votacao}/votos")
        votos = resposta["dados"] if resposta else []
        if votos:
            # o JSON de cada voto não diz de que votação é -> guardamos o id junto
            resultado.append({"idVotacao": id_votacao, "votos": votos})
        if i % 20 == 0:
            print(f"   {i}/{len(plenario)} consultadas ({len(resultado)} nominais)")
    print(f"   -> {len(resultado)} votações nominais com votos")
    return resultado


def meses_da_janela(inicio, fim):
    """Lista os (ano, mes) que a janela toca. Ex.: 10/11 a 28/11 -> [(2026, 11)];
    20/10 a 28/11 -> [(2026, 10), (2026, 11)]. A API de despesas filtra por mês, não por dia."""
    meses = []
    ano, mes = inicio.year, inicio.month
    while (ano, mes) <= (fim.year, fim.month):
        meses.append((ano, mes))
        ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    return meses


def despesas_de_um_deputado(id_deputado, meses):
    """Todas as despesas de UM deputado nos meses pedidos (cada mês pode ter várias páginas)."""
    despesas = []
    for ano, mes in meses:
        dados = buscar_todas_paginas(f"/deputados/{id_deputado}/despesas",
                                     {"ano": ano, "mes": mes}, silencioso=True)
        for d in dados:
            d["idDeputado"] = id_deputado     # a despesa não diz de quem é -> guardamos junto
        despesas.extend(dados)
    return despesas


def extrair_despesas(deputados, inicio, fim, trabalhadores=5):
    """Fato: cota parlamentar de TODOS os deputados, em paralelo.

    Um por vez seriam ~513 x meses x páginas chamadas em fila (~10 min).
    Com 5 'trabalhadores' (threads), 5 deputados são consultados ao mesmo tempo -> ~5x mais rápido.
    Não usamos 50: a API é pública e gratuita, não queremos sobrecarregá-la (nem ser bloqueados).
    """
    meses = meses_da_janela(inicio, fim)
    ids = [d["id"] for d in deputados]
    print(f"\n[despesas] {len(ids)} deputados | meses {meses} | {trabalhadores} em paralelo")

    todas = []
    with ThreadPoolExecutor(max_workers=trabalhadores) as pool:
        # cada 'future' é uma tarefa em andamento: "despesas do deputado X"
        futuros = {pool.submit(despesas_de_um_deputado, i, meses): i for i in ids}
        for n, futuro in enumerate(as_completed(futuros), start=1):   # na ordem em que terminam
            try:
                todas.extend(futuro.result())
            except RuntimeError as erro:          # um deputado falhou de vez: avisa e segue
                print(f"   ! deputado {futuros[futuro]} ignorado: {erro}")
            if n % 100 == 0:
                print(f"   {n}/{len(ids)} deputados ({len(todas)} despesas)")
    return todas


def main():
    parser = argparse.ArgumentParser(description="Extração da API da Câmara")
    parser.add_argument("--dias", type=int, default=7, help="janela em dias até hoje (padrão 7)")
    executar(parser.parse_args().dias)


def executar(dias):
    """Extrai tudo para data/raw/<hoje>/ (chamado pelo main e pelo pipeline.py)."""
    hoje = date.today()
    inicio = hoje - timedelta(days=dias)

    # Dimensões
    deputados = extrair_deputados()
    salvar_raw("deputados", deputados, hoje)
    salvar_raw("partidos", extrair_partidos(), hoje)

    # Fatos
    salvar_raw("proposicoes", extrair_proposicoes(inicio, hoje), hoje)
    votacoes = extrair_votacoes(inicio, hoje)
    salvar_raw("votacoes", votacoes, hoje)
    salvar_raw("votos", extrair_votos(votacoes), hoje)
    salvar_raw("despesas", extrair_despesas(deputados, inicio, hoje), hoje)

    print("\nExtração concluída.")


if __name__ == "__main__":
    main()
