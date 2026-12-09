"""
Etapa 4 — Camada de IA: classificação temática das proposições por EMBEDDINGS (Caminho A).

Ideia:
1. Um "embedding" transforma um texto numa lista de números (vetor) que representa o SIGNIFICADO.
   Textos com sentido parecido viram vetores parecidos — mesmo sem palavras em comum.
2. Cada tema é descrito por várias FRASES CURTAS. Geramos o vetor de cada frase e de cada ementa.
3. Medimos a SIMILARIDADE DE COSSENO entre a ementa e cada frase; o tema da frase mais parecida vence.

Três ajustes que fizeram a diferença (testados em 28/11 — ver nota do projeto):
- LIMPEZA: "Altera a Lei nº 9.394, de 20 de dezembro de 1996, para ..." -> fica só o que vem depois do "para".
- FRASES CURTAS por tema (em vez de 1 descrição longa, que "atrai" tudo).
- CENTRALIZAÇÃO: subtrai a média dos vetores das ementas -> remove o "juridiquês" que todas têm em comum
  e as notas se espalham (antes ficavam todas grudadas entre 0,86 e 0,90).

Modelo: intfloat/multilingual-e5-large — roda LOCALMENTE (custo R$ 0, sem chave de API, entende português).

Como rodar (de qualquer pasta):
    D:\\venvs\\radar\\Scripts\\python.exe src\\ia_temas.py
"""
import os
import re
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HOME", r"D:\hf_cache")   # modelo (~2,2 GB) guardado no drive D

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sqlalchemy import text  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from carga import conectar  # noqa: E402

MODELO = "intfloat/multilingual-e5-large"

# ---------------------------------------------------------------------------
# Régua de temas: várias frases curtas por tema.
# ---------------------------------------------------------------------------
TEMAS = {
    "Religião e liberdade religiosa": [
        "igrejas e templos religiosos", "liberdade de culto e de crença religiosa",
        "imunidade tributária de templos de qualquer culto", "entidades e organizações religiosas",
        "intolerância religiosa e profanação de locais de culto", "ensino religioso e escolas confessionais",
        "pastores, padres e líderes religiosos", "fé, espiritualidade e turismo religioso",
    ],
    "Internet e conteúdo digital": [
        "redes sociais e plataformas digitais", "criadores de conteúdo e influenciadores digitais",
        "moderação e remoção de conteúdo na internet", "desinformação e notícias falsas na internet",
        "inteligência artificial e algoritmos", "proteção de dados pessoais e LGPD",
        "crimes cibernéticos e golpes pela internet", "Marco Civil da Internet",
    ],
    "Saúde": ["sistema único de saúde e hospitais", "medicamentos e tratamento de doenças",
              "vacinação e vigilância sanitária", "planos de saúde", "saúde mental e atenção psicossocial"],
    "Educação": ["escolas e educação básica", "universidades e ensino superior",
                 "professores e profissionais da educação", "matrícula e direitos dos estudantes"],
    "Tributação e economia": ["impostos e tributos", "benefícios e isenções fiscais", "dívidas, crédito e bancos",
                              "direito do consumidor", "finanças e orçamento público"],
    "Trabalho e previdência": ["direitos trabalhistas e CLT", "aposentadoria e previdência social",
                               "seguro-desemprego", "jornada e descanso do trabalhador"],
    "Segurança pública e justiça": ["crimes e aumento de penas", "código penal e processo penal",
                                    "polícia e segurança pública", "violência e medidas protetivas", "armas de fogo"],
    "Meio ambiente e agropecuária": ["incêndios florestais e desmatamento", "proteção ambiental e clima",
                                     "agricultura e produtor rural", "pesca e recursos naturais", "proteção dos animais"],
    "Infraestrutura, transporte e energia": ["rodovias, trânsito e transporte", "energia elétrica e combustíveis",
                                             "telecomunicações e banda larga", "obras públicas e saneamento", "habitação"],
    "Direitos sociais e cidadania": ["direitos da criança e do adolescente", "direitos das pessoas com deficiência",
                                     "direitos da mulher", "direitos dos idosos", "povos indígenas e igualdade racial",
                                     "assistência social"],
    "Administração pública e política": ["eleições e partidos políticos", "licitações e contratos públicos",
                                         "servidores e órgãos públicos", "transparência e gestão pública"],
    "Homenagens e datas comemorativas": ["institui dia nacional comemorativo",
                                         "institui semana nacional de conscientização",
                                         "homenagem e título honorífico", "denomina rodovia ou obra pública"],
    "Comunicação e radiodifusão": ["outorga de rádio comunitária", "renovação de concessão de radiodifusão",
                                   "emissora de rádio e televisão"],
}

# Temas que disparam ALERTA (ângulo escolhido pelo usuário) — usados no n8n (Etapa 5).
# ALERTA HÍBRIDO = 3 condições juntas:
#   1) o embedding classificou num tema crítico;
#   2) com similaridade >= LIMIAR_ALERTA (classificação "forte");
#   3) a ementa tem pelo menos uma palavra típica do tema (confirmação independente).
# Motivo: o embedding sozinho deu falso alarme (ex.: "ISS de Qualquer Natureza" ~ "templos de qualquer culto").
TEMAS_CRITICOS = {
    "Religião e liberdade religiosa":
        r"\b(igrejas?|templos?|religi\w*|cultos?|evangélic\w*|católic\w*|crenças?|missionári\w*|capelan\w*"
        r"|confessiona\w*|pastor(es)?|padres?|fé|espiritualidade|sagrad\w*"
        r"|missas?|romarias?|procissã\w*|procissõ\w*|padroeir\w*|devoç\w*|santuári\w*|cristo|divino)\b",
        # 08/12: "Missa de Cristo Rei" (sim 0,17) não alertava porque "missa" faltava na lista
    "Internet e conteúdo digital":
        r"\b(internet|digita\w*|redes? socia\w*|plataformas?|aplicativos?|algoritm\w*|inteligência artificial"
        r"|automatizad\w*|dados pessoais|ciberné?t\w*|virtua\w*|influenciador\w*|conteúdos?|impulsionamento|vídeos?)\b",
}
# Abaixo desta similaridade, a classificação é "fraca" -> não dispara alerta (calibrado no gabarito)
LIMIAR_ALERTA = 0.15   # gabarito 28/11: recall 95%, precisão 76% só com embedding (religião, 431 proposições)


def marcar_alerta(df):
    """True quando as 3 condições do alerta híbrido são atendidas."""
    def confere(linha):
        padrao = TEMAS_CRITICOS.get(linha.tema)
        return bool(padrao and linha.tema_similaridade >= LIMIAR_ALERTA
                    and re.search(padrao, linha.ementa, flags=re.I))
    return df.apply(confere, axis=1)


# ---------------------------------------------------------------------------
def limpar_ementa(ementa):
    """Tira o 'juridiquês' que não diz nada sobre o tema."""
    e = ementa
    if re.match(r"^(altera|acrescenta|modifica|revoga|inclui)", e, re.I):
        e = re.sub(r"^.*?\bpara\s+", "", e, count=1)          # fica o que vem depois do 1º "para"
    e = re.sub(r"(Lei|Decreto-Lei|Lei Complementar)(\s*n\.?\s*[º°o])?\s*[\d\.\/]+(,? de \d+º? de \w+ de \d{4})?", "",
               e, flags=re.I)                    # tira "Lei nº 9.394, de 20 de dezembro de 1996" (e "n.º", "n°")
    e = re.sub(r"de qualquer natureza", "", e, flags=re.I)   # "ISS de Qualquer Natureza" confundia com "templos de qualquer culto"
    return e.strip()


def carregar_modelo():
    from sentence_transformers import SentenceTransformer
    print(f"Carregando modelo {MODELO}...")
    return SentenceTransformer(MODELO)   # sem trust_remote_code: não executa código de terceiros


def gerar_embeddings(modelo, textos):
    """Texto -> vetor de 1024 números. O e5 pede o prefixo 'query: '; normalizar deixa o cosseno = produto escalar."""
    return modelo.encode([f"query: {t}" for t in textos], normalize_embeddings=True, batch_size=16,
                         show_progress_bar=False)


def classificar(modelo, ementas):
    """Devolve (tema, similaridade) para cada ementa."""
    rotulos = [tema for tema, frases in TEMAS.items() for _ in frases]
    vet_frases = gerar_embeddings(modelo, [f for frases in TEMAS.values() for f in frases])
    vet_ementas = gerar_embeddings(modelo, [limpar_ementa(e) for e in ementas])

    # centralização: subtrai a média das ementas (o que todas têm em comum) e volta a normalizar
    media = vet_ementas.mean(axis=0)
    vet_ementas = vet_ementas - media
    vet_frases = vet_frases - media
    vet_ementas /= np.linalg.norm(vet_ementas, axis=1, keepdims=True)
    vet_frases /= np.linalg.norm(vet_frases, axis=1, keepdims=True)

    similaridade = vet_ementas @ vet_frases.T          # (N ementas x total de frases)
    melhor = similaridade.argmax(axis=1)
    return [rotulos[i] for i in melhor], similaridade.max(axis=1)


def gravar_temas(engine, df):
    """UPDATE em lote via tabela temporária."""
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE fato_proposicoes ADD COLUMN IF NOT EXISTS alerta BOOLEAN DEFAULT FALSE"))
        conn.execute(text("ALTER TABLE fato_proposicoes ADD COLUMN IF NOT EXISTS alerta_enviado BOOLEAN DEFAULT FALSE"))
        df[["id_proposicao", "tema", "tema_similaridade", "alerta"]].to_sql("stg_temas", conn, if_exists="replace",
                                                                           index=False)
        conn.execute(text("""
            UPDATE fato_proposicoes p
               SET tema = s.tema, tema_similaridade = s.tema_similaridade, alerta = s.alerta
              FROM stg_temas s
             WHERE p.id_proposicao = s.id_proposicao
        """))
        conn.execute(text("DROP TABLE stg_temas"))


def main():
    engine = conectar()
    # Reclassifica TODAS: a centralização usa a média do conjunto inteiro, então é mais estável com tudo junto
    df = pd.read_sql("SELECT id_proposicao, sigla_tipo, ementa FROM fato_proposicoes", engine)
    if df.empty:
        print("Nenhuma proposição no banco. Rode antes extracao.py e carga.py.")
        return

    modelo = carregar_modelo()
    inicio = time.perf_counter()
    df["tema"], df["tema_similaridade"] = classificar(modelo, df["ementa"].tolist())
    segundos = time.perf_counter() - inicio
    df["tema_similaridade"] = df["tema_similaridade"].astype(float).round(4)
    df["alerta"] = marcar_alerta(df)
    gravar_temas(engine, df)

    print(f"\n{len(df)} proposições classificadas em {segundos:.0f}s | custo: R$ 0,00 (modelo local)")
    print("\nDistribuição por tema")
    print(df["tema"].value_counts().to_string())
    alertas = df[df["alerta"]]
    print(f"\nALERTAS (tema crítico + similaridade >= {LIMIAR_ALERTA} + palavra do tema): {len(alertas)}")
    for _, linha in alertas.iterrows():
        print(f"   [{linha.tema} | {linha.tema_similaridade:.2f}] {linha.sigla_tipo} {linha.id_proposicao}: "
              f"{linha.ementa[:100]}")


if __name__ == "__main__":
    main()
