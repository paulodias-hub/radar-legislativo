"""
Pipeline completo do Radar Legislativo — UM comando roda tudo, na ordem:

    1. Extração      (extracao.py)      API da Câmara -> data/raw/<hoje>/*.json
    2. Transformação (transformacao.py) validações Pandas -> 6 tabelas      } feitas juntas
    3. Carga         (carga.py)         upsert idempotente no Supabase      } pelo carga.py
    4. IA            (ia_temas.py)      tema + alerta em fato_proposicoes

É este comando que o n8n chama todo dia às 06h (Etapa 5).
Se uma etapa falhar, o pipeline PARA (não adianta carregar dado de uma extração quebrada)
e devolve código de saída 1 -> o n8n percebe a falha.

Como rodar (de qualquer pasta):
    D:\\venvs\\radar\\Scripts\\python.exe src\\pipeline.py --dias 2     # rotina diária (janela curta + folga)
    D:\\venvs\\radar\\Scripts\\python.exe src\\pipeline.py --dias 30    # carga inicial de 30 dias
"""
import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import carga  # noqa: E402
import extracao  # noqa: E402
import ia_temas  # noqa: E402


def etapa(nome, funcao, *args):
    print(f"\n{'=' * 70}\n>>> {nome}\n{'=' * 70}")
    inicio = time.perf_counter()
    funcao(*args)
    print(f"<<< {nome}: ok em {time.perf_counter() - inicio:.0f}s")


def main():
    parser = argparse.ArgumentParser(description="Pipeline completo do Radar Legislativo")
    parser.add_argument("--dias", type=int, default=2, help="janela da extração (padrão 2: ontem + hoje)")
    args = parser.parse_args()

    print(f"Radar Legislativo — início {datetime.now():%d/%m/%Y %H:%M} | janela {args.dias} dias")
    inicio = time.perf_counter()
    try:
        etapa("1. Extração", extracao.executar, args.dias)
        etapa("2+3. Transformação e carga", carga.main)
        etapa("4. IA (temas e alertas)", ia_temas.main)
    except Exception as erro:  # qualquer falha: mensagem clara + registro + código 1
        mensagem = f"{type(erro).__name__}: {erro}"
        print(f"\n!!! PIPELINE FALHOU: {mensagem}")
        registrar_execucao("falha", args.dias, time.perf_counter() - inicio, mensagem)
        sys.exit(1)
    duracao = time.perf_counter() - inicio
    registrar_execucao("ok", args.dias, duracao)
    print(f"\nPipeline concluído em {duracao / 60:.1f} min.")


def registrar_execucao(status, dias, segundos, erro=None):
    """Guarda cada execução na tabela execucoes_pipeline -> o n8n confere se rodou hoje e se deu certo
    (monitoramento). Se nem o banco responder, só avisa no terminal: o n8n vai notar a ausência do registro."""
    from sqlalchemy import text
    try:
        with carga.conectar().begin() as conn:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS execucoes_pipeline (
                    id SERIAL PRIMARY KEY, executado_em TIMESTAMPTZ DEFAULT now(),
                    status TEXT NOT NULL, dias INTEGER, duracao_s REAL, erro TEXT)"""))
            conn.execute(text("INSERT INTO execucoes_pipeline (status, dias, duracao_s, erro) "
                              "VALUES (:s, :d, :t, :e)"), {"s": status, "d": dias, "t": round(segundos, 1),
                                                           "e": (erro or "")[:500] or None})
    except Exception as falha:
        print(f"(não consegui registrar a execução no banco: {falha})")


if __name__ == "__main__":
    main()
