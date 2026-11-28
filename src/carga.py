"""
Etapa 3b — Carga no PostgreSQL (Supabase).

1. Cria as tabelas (sql/01_criar_tabelas.sql) se ainda não existirem.
2. Pega as tabelas limpas da Etapa 3a (transformacao.py).
3. Faz UPSERT: insere o que é novo e atualiza o que já existe.
   -> rodar 2 vezes NÃO duplica nada (isso se chama carga IDEMPOTENTE).

Precisa do .env com DATABASE_URL (ver .env.exemplo).

Como rodar (de qualquer pasta):
    D:\\venvs\\radar\\Scripts\\python.exe src\\carga.py
"""
import os
import sys
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parent))
from transformacao import RAIZ_PROJETO, pasta_mais_recente, transformar  # noqa: E402

# Ordem importa: dimensões antes dos fatos (o voto precisa que o deputado já exista)
# tabela -> chave primária
TABELAS = {
    "dim_partidos": ["id_partido"],
    "dim_deputados": ["id_deputado"],
    "fato_proposicoes": ["id_proposicao"],
    "fato_votacoes": ["id_votacao"],
    "fato_votos": ["id_votacao", "id_deputado"],
    "fato_despesas": ["chave_despesa"],
}


def conectar():
    """Lê a URL do banco do .env (o segredo nunca fica escrito no código)."""
    load_dotenv(RAIZ_PROJETO / ".env")
    url = os.getenv("DATABASE_URL")
    if not url or "SENHA" in url:
        raise SystemExit("Configure DATABASE_URL no ficheiro .env (copie de .env.exemplo).")
    # o Supabase dá 'postgresql://...'; o SQLAlchemy quer saber o driver -> 'postgresql+psycopg2://...'
    url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return create_engine(url, pool_pre_ping=True)


def criar_tabelas(engine):
    ddl = (RAIZ_PROJETO / "sql" / "01_criar_tabelas.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.exec_driver_sql(ddl)
    print("Tabelas verificadas/criadas.")


def upsert(engine, tabela, df, chave):
    """INSERT ... ON CONFLICT DO UPDATE via tabela temporária (staging).

    1) joga o DataFrame numa tabela de passagem 'stg_<tabela>'
    2) copia de lá para a tabela final: se a chave já existe, atualiza; senão, insere
    3) apaga a tabela de passagem
    Tudo numa TRANSAÇÃO: ou entra tudo, ou nada (sem carga pela metade).
    """
    if df.empty:
        print(f"   {tabela:<18}     0 linhas (nada a carregar)")
        return
    stg = f"stg_{tabela}"
    colunas = list(df.columns)
    lista = ", ".join(colunas)
    atualizar = ", ".join(f"{c} = EXCLUDED.{c}" for c in colunas if c not in chave)
    acao = f"DO UPDATE SET {atualizar}" if atualizar else "DO NOTHING"

    with engine.begin() as conn:
        df.to_sql(stg, conn, if_exists="replace", index=False)
        resultado = conn.execute(text(f"""
            INSERT INTO {tabela} ({lista})
            SELECT {lista} FROM {stg}
            ON CONFLICT ({", ".join(chave)}) {acao}
        """))
        conn.execute(text(f"DROP TABLE {stg}"))
    print(f"   {tabela:<18}{resultado.rowcount:>6} linhas inseridas/atualizadas")


def preparar(tabelas):
    """Últimos ajustes para casar com o SQL."""
    desp = tabelas["fato_despesas"].copy()
    desp["chave_despesa"] = (desp["id_deputado"].astype(str) + "-" + desp["cod_documento"].fillna("sem-doc")
                             + "-" + desp["parcela"].fillna(0).astype(str)
                             + "-" + desp["valor_documento"].map("{:.2f}".format))
    desp = desp.drop_duplicates("chave_despesa")
    tabelas["fato_despesas"] = desp
    tabelas["fato_votacoes"]["data"] = tabelas["fato_votacoes"]["data"].dt.date
    tabelas["fato_despesas"]["data_documento"] = tabelas["fato_despesas"]["data_documento"].dt.date
    return tabelas


def contar(engine):
    print("\nTotal no banco agora")
    with engine.connect() as conn:
        for tabela in TABELAS:
            n = conn.execute(text(f"SELECT COUNT(*) FROM {tabela}")).scalar()
            print(f"   {tabela:<18}{n:>6}")


def main():
    engine = conectar()
    criar_tabelas(engine)
    tabelas = preparar(transformar(pasta_mais_recente()))
    print("\nCarregando")
    for tabela, chave in TABELAS.items():
        upsert(engine, tabela, tabelas[tabela], chave)
    contar(engine)


if __name__ == "__main__":
    main()
