"""
Etapa 3a — Transformação e validação com Pandas.

Lê o JSON bruto de data/raw/<data>/, limpa, valida e monta 6 tabelas no modelo fato/dimensão:
    dimensões: dim_partidos, dim_deputados
    fatos:     fato_proposicoes, fato_votacoes, fato_votos, fato_despesas

Grava um CSV de cada tabela em data/processed/<data>/ (para você abrir e conferir no Excel)
e devolve os DataFrames para a Etapa 3b (carga no PostgreSQL).

Como rodar (de qualquer pasta):
    C:\\venvs\\radar\\Scripts\\python.exe src\\transformacao.py
"""
import json
from pathlib import Path

import pandas as pd

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
PASTA_RAW = RAIZ_PROJETO / "data" / "raw"
PASTA_PROCESSED = RAIZ_PROJETO / "data" / "processed"


# ---------------------------------------------------------------------------
# Utilitários
# ---------------------------------------------------------------------------
def pasta_mais_recente():
    """A extração cria uma pasta por dia; usamos a última."""
    pastas = sorted(p for p in PASTA_RAW.iterdir() if p.is_dir())
    if not pastas:
        raise FileNotFoundError("Nenhuma extração em data/raw. Rode primeiro src/extracao.py")
    return pastas[-1]


def ler_raw(pasta, nome):
    with open(pasta / f"{nome}.json", encoding="utf-8") as f:
        return json.load(f)


def id_da_uri(serie):
    """'https://.../partidos/36899' -> 36899. A API às vezes só dá a URL, não o id."""
    return pd.to_numeric(serie.str.rsplit("/", n=1).str[-1], errors="coerce").astype("Int64")


class Relatorio:
    """Guarda quantas linhas cada regra de validação removeu (vai para o README e para a apresentação)."""

    def __init__(self):
        self.linhas = []

    def regra(self, tabela, descricao, df_antes, df_depois):
        removidas = len(df_antes) - len(df_depois)
        self.linhas.append((tabela, descricao, removidas))
        return df_depois

    def imprimir(self):
        print("\nRelatório de validação")
        print(f"{'tabela':<18}{'regra':<48}{'removidas':>9}")
        for tabela, descricao, removidas in self.linhas:
            valor = f"+{-removidas}" if removidas < 0 else str(removidas)   # negativo = linhas adicionadas
            print(f"{tabela:<18}{descricao:<48}{valor:>9}")


# ---------------------------------------------------------------------------
# Regras de validação reutilizáveis (cada uma devolve o DataFrame filtrado)
# ---------------------------------------------------------------------------
def sem_nulos(df, colunas):
    """Campos obrigatórios: linha sem eles não serve para nada -> sai."""
    return df.dropna(subset=colunas)


def sem_duplicados(df, chave):
    """Mesma chave = mesmo registro. Fica a primeira ocorrência."""
    return df.drop_duplicates(subset=chave, keep="first")


def data_no_intervalo(df, coluna, inicio, fim):
    """Datas fora do intervalo plausível (futuro, ou antigas demais) são erro de cadastro."""
    return df[(df[coluna] >= inicio) & (df[coluna] <= fim)]


# ---------------------------------------------------------------------------
# Uma função por tabela
# ---------------------------------------------------------------------------
def transformar_partidos(pasta, rel):
    df = pd.json_normalize(ler_raw(pasta, "partidos"))
    df = df.rename(columns={"id": "id_partido", "sigla": "sigla", "nome": "nome"})[["id_partido", "sigla", "nome"]]
    df = rel.regra("dim_partidos", "sem nulos (id, sigla)", df, sem_nulos(df, ["id_partido", "sigla"]))
    df = rel.regra("dim_partidos", "sem duplicados (id)", df, sem_duplicados(df, ["id_partido"]))
    return df


def transformar_deputados(pasta, rel):
    df = pd.json_normalize(ler_raw(pasta, "deputados"))
    df["id_partido"] = id_da_uri(df["uriPartido"])
    df = df.rename(columns={
        "id": "id_deputado", "nome": "nome", "siglaPartido": "sigla_partido",
        "siglaUf": "sigla_uf", "urlFoto": "url_foto", "email": "email",
    })[["id_deputado", "nome", "sigla_partido", "id_partido", "sigla_uf", "url_foto", "email"]]
    df = rel.regra("dim_deputados", "sem nulos (id, nome)", df, sem_nulos(df, ["id_deputado", "nome"]))
    df = rel.regra("dim_deputados", "sem duplicados (id)", df, sem_duplicados(df, ["id_deputado"]))
    return df


def transformar_proposicoes(pasta, rel, dia):
    df = pd.json_normalize(ler_raw(pasta, "proposicoes"))
    df["data_apresentacao"] = pd.to_datetime(df["dataApresentacao"], errors="coerce")
    df = df.rename(columns={
        "id": "id_proposicao", "siglaTipo": "sigla_tipo", "codTipo": "cod_tipo",
        "numero": "numero", "ano": "ano", "ementa": "ementa",
    })[["id_proposicao", "sigla_tipo", "cod_tipo", "numero", "ano", "ementa", "data_apresentacao"]]
    df["ementa"] = df["ementa"].str.strip()
    df = rel.regra("fato_proposicoes", "sem nulos (id, tipo, ementa, data)", df,
                   sem_nulos(df, ["id_proposicao", "sigla_tipo", "ementa", "data_apresentacao"]))
    df = rel.regra("fato_proposicoes", "ementa não vazia", df, df[df["ementa"].str.len() > 0])
    df = rel.regra("fato_proposicoes", "data entre 1988 e hoje", df,
                   data_no_intervalo(df, "data_apresentacao", pd.Timestamp("1988-10-05"), dia + pd.Timedelta(days=1)))
    df = rel.regra("fato_proposicoes", "sem duplicados (id)", df, sem_duplicados(df, ["id_proposicao"]))
    return df


def transformar_votacoes(pasta, rel, dia):
    df = pd.json_normalize(ler_raw(pasta, "votacoes"))
    df["data"] = pd.to_datetime(df["data"], errors="coerce")
    df["data_hora_registro"] = pd.to_datetime(df["dataHoraRegistro"], errors="coerce")
    # a ligação votação -> proposição só vem como URL; extraímos o id (muitas votações não têm)
    df["id_proposicao_objeto"] = id_da_uri(df["uriProposicaoObjeto"].fillna(""))
    # aprovacao: 1 = aprovada, 0 = rejeitada, nulo = sem resultado registrado (mantemos como nulo)
    df["aprovacao"] = df["aprovacao"].astype("Int64")
    df = df.rename(columns={"id": "id_votacao", "siglaOrgao": "sigla_orgao", "descricao": "descricao"})[
        ["id_votacao", "data", "data_hora_registro", "sigla_orgao", "descricao", "aprovacao", "id_proposicao_objeto"]]
    df = rel.regra("fato_votacoes", "sem nulos (id, data, órgão)", df,
                   sem_nulos(df, ["id_votacao", "data", "sigla_orgao"]))
    df = rel.regra("fato_votacoes", "data não futura", df,
                   data_no_intervalo(df, "data", pd.Timestamp("1988-10-05"), dia + pd.Timedelta(days=1)))
    df = rel.regra("fato_votacoes", "sem duplicados (id)", df, sem_duplicados(df, ["id_votacao"]))
    return df


def transformar_votos(pasta, rel):
    # o raw é [{"idVotacao": X, "votos": [...]}] -> "achatamos" para uma linha por voto
    linhas = [{"idVotacao": bloco["idVotacao"], **voto} for bloco in ler_raw(pasta, "votos") for voto in bloco["votos"]]
    df = pd.json_normalize(linhas)
    if df.empty:
        return pd.DataFrame(columns=["id_votacao", "id_deputado", "tipo_voto", "sigla_partido", "data_registro_voto"])
    df["data_registro_voto"] = pd.to_datetime(df["dataRegistroVoto"], errors="coerce")
    df = df.rename(columns={
        "idVotacao": "id_votacao", "deputado_.id": "id_deputado", "tipoVoto": "tipo_voto",
        # partido NO MOMENTO do voto (o deputado pode trocar de partido depois)
        "deputado_.siglaPartido": "sigla_partido",
    })[["id_votacao", "id_deputado", "tipo_voto", "sigla_partido", "data_registro_voto"]]
    df = rel.regra("fato_votos", "sem nulos (votação, deputado, voto)", df,
                   sem_nulos(df, ["id_votacao", "id_deputado", "tipo_voto"]))
    df = rel.regra("fato_votos", "1 voto por deputado por votação", df,
                   sem_duplicados(df, ["id_votacao", "id_deputado"]))
    return df


def transformar_despesas(pasta, rel, dia):
    df = pd.json_normalize(ler_raw(pasta, "despesas"))
    df["data_documento"] = pd.to_datetime(df["dataDocumento"], errors="coerce").dt.normalize()
    df = df.rename(columns={
        "idDeputado": "id_deputado", "ano": "ano", "mes": "mes", "tipoDespesa": "tipo_despesa",
        "codDocumento": "cod_documento", "tipoDocumento": "tipo_documento",
        "valorDocumento": "valor_documento", "valorLiquido": "valor_liquido", "valorGlosa": "valor_glosa",
        "nomeFornecedor": "nome_fornecedor", "cnpjCpfFornecedor": "cnpj_cpf_fornecedor",
        "urlDocumento": "url_documento", "parcela": "parcela",
    })[["id_deputado", "ano", "mes", "tipo_despesa", "cod_documento", "tipo_documento", "data_documento",
        "valor_documento", "valor_liquido", "valor_glosa", "nome_fornecedor", "cnpj_cpf_fornecedor",
        "url_documento", "parcela"]]
    df["tipo_despesa"] = df["tipo_despesa"].str.strip().str.rstrip(".")
    df["parcela"] = df["parcela"].astype("Int64")          # inteiro que aceita vazio

    df = rel.regra("fato_despesas", "sem nulos (deputado, tipo, valor)", df,
                   sem_nulos(df, ["id_deputado", "tipo_despesa", "valor_documento"]))
    # DECISÃO (Etapa 2): valor_liquido vem com sinal invertido em ~95% dos casos; valor_documento é o valor da
    # nota fiscal e nunca é negativo -> é ele que validamos e usamos como "valor gasto".
    df = rel.regra("fato_despesas", "valor_documento > 0", df, df[df["valor_documento"] > 0])
    # despesa pode ser declarada meses depois do documento -> aceitamos documentos de até 1 ano atrás
    df = rel.regra("fato_despesas", "data do documento: último ano, não futura", df,
                   df[df["data_documento"].isna() |
                      df["data_documento"].between(dia - pd.Timedelta(days=366), dia + pd.Timedelta(days=1))])
    df = rel.regra("fato_despesas", "sem duplicados (deputado, documento, parcela)", df,
                   sem_duplicados(df, ["id_deputado", "cod_documento", "parcela", "valor_documento"]))
    return df


# ---------------------------------------------------------------------------
# Orquestração
# ---------------------------------------------------------------------------
def transformar(pasta=None):
    """Devolve {nome_tabela: DataFrame}. É isto que a Etapa 3b carrega no banco."""
    pasta = pasta or pasta_mais_recente()
    dia = pd.Timestamp(pasta.name)
    print(f"Transformando {pasta.relative_to(RAIZ_PROJETO)}")
    rel = Relatorio()

    tabelas = {
        "dim_partidos": transformar_partidos(pasta, rel),
        "dim_deputados": transformar_deputados(pasta, rel),
        "fato_proposicoes": transformar_proposicoes(pasta, rel, dia),
        "fato_votacoes": transformar_votacoes(pasta, rel, dia),
        "fato_votos": transformar_votos(pasta, rel),
        "fato_despesas": transformar_despesas(pasta, rel, dia),
    }
    tabelas["dim_deputados"] = completar_deputados(tabelas["dim_deputados"], pasta, rel)
    rel.imprimir()
    return tabelas


def completar_deputados(dep, pasta, rel):
    """Integridade referencial: todo id_deputado usado num voto TEM de existir na dimensão.

    A lista /deputados só traz quem está em exercício HOJE; suplentes que já saíram votaram e
    ficariam "órfãos" (no banco, a chave estrangeira recusaria o voto). Completamos a dimensão
    com os dados do próprio voto.
    """
    linhas = [voto["deputado_"] for bloco in ler_raw(pasta, "votos") for voto in bloco["votos"]]
    extra = pd.json_normalize(linhas)
    if extra.empty:
        return dep
    extra = extra[~extra["id"].isin(dep["id_deputado"])].drop_duplicates("id")
    extra["id_partido"] = id_da_uri(extra["uriPartido"])
    extra = extra.rename(columns={
        "id": "id_deputado", "nome": "nome", "siglaPartido": "sigla_partido",
        "siglaUf": "sigla_uf", "urlFoto": "url_foto", "email": "email",
    })[dep.columns]
    rel.linhas.append(("dim_deputados", "ADICIONADOS (votaram, fora de exercício)", -len(extra)))
    return pd.concat([dep, extra], ignore_index=True)


def salvar_csv(tabelas, nome_pasta):
    destino = PASTA_PROCESSED / nome_pasta
    destino.mkdir(parents=True, exist_ok=True)
    print("\nTabelas finais")
    for nome, df in tabelas.items():
        # utf-8-sig = o Excel abre com os acentos certos
        df.to_csv(destino / f"{nome}.csv", index=False, encoding="utf-8-sig", sep=";", decimal=",")
        print(f"   {nome:<18}{len(df):>6} linhas")
    print(f"\nCSVs em {destino.relative_to(RAIZ_PROJETO)}")


if __name__ == "__main__":
    pasta = pasta_mais_recente()
    salvar_csv(transformar(pasta), pasta.name)
