"""One real AutoRAG trial with local Ollama models. Takes about a minute.

Not part of the normal test run. Start it with: uv run --extra autorag pytest -m autorag
Running this file by its path alone selects nothing; the -m autorag part is needed.

The first run needs internet: AutoRAG downloads two small tokenizers from Hugging Face to count
tokens. The first run after installing can also take several minutes.

If NLTK reports "Security Violation", the packages were installed as hard links. Reinstall them
with: uv sync --extra autorag --reinstall
"""

import json
import urllib.request
from datetime import datetime
from importlib.util import find_spec

import pytest

OLLAMA = "http://localhost:11434"
EMBEDDING_MODEL = "nomic-embed-text"
CHAT_MODEL = "qwen3:4b-instruct"

PASSAGES = {
    "leave": "Marlowe Tin Works gives every employee 27 days of paid leave per year.",
    "dog": "Dogs are allowed in the Marlowe office on Thursdays only.",
    "vpn": "The Marlowe VPN is called Kestrel and needs a hardware key.",
    "lunch": "Lunch is served in the Copper Room from 12:15 to 13:05.",
    "parking": "Visitor parking is on level 3 behind the blue gate.",
}

# (question, passage that answers it, expected answer)
QUESTIONS = [
    ("How many days of paid leave does every employee get per year?", "leave", "27 days"),
    ("On which day are dogs allowed in the office?", "dog", "Thursday"),
    ("What is the VPN called?", "vpn", "Kestrel"),
    ("In which room is lunch served?", "lunch", "The Copper Room"),
    # Deliberately wrong answer key: it is about the VPN and parking, not lunch. This must cost
    # recall, which shows the scores are measured and not just always perfect.
    ("Does the VPN hardware key open the blue visitor parking gate?", "lunch", "No"),
]
TOP_K = 2

# Values such as "(0.7, 0.7)" need the quotes: AutoRAG turns that text into a pair of numbers.
# The same number twice, with test_weight_size 1, stops AutoRAG from tuning the weight itself.
CONFIG = f"""
vectordb:
  - name: local
    db_type: chroma
    client_type: persistent
    embedding_model:
      - type: ollama
        model_name: {EMBEDDING_MODEL}
    collection_name: local
    path: ${{PROJECT_DIR}}/resources/chroma
node_lines:
  - node_line_name: retrieve
    nodes:
      - node_type: lexical_retrieval
        strategy: {{metrics: [retrieval_recall, retrieval_precision]}}
        top_k: {TOP_K}
        modules: [{{module_type: bm25, bm25_tokenizer: porter_stemmer}}]
      - node_type: semantic_retrieval
        strategy: {{metrics: [retrieval_recall, retrieval_precision]}}
        top_k: {TOP_K}
        modules: [{{module_type: vectordb, vectordb: local}}]
      - node_type: hybrid_retrieval
        strategy: {{metrics: [retrieval_recall, retrieval_precision]}}
        top_k: {TOP_K}
        modules:
          - module_type: hybrid_cc
            normalize_method: mm
            weight_range: "(0.7, 0.7)"
            test_weight_size: 1
  - node_line_name: answer
    nodes:
      - node_type: prompt_maker
        strategy: {{metrics: [rouge]}}
        modules:
          - module_type: fstring
            prompt: "Answer briefly.\\nPassages: {{retrieved_contents}}\\nQuestion: {{query}}"
      - node_type: generator
        strategy: {{metrics: [rouge]}}
        modules:
          - module_type: llama_index_llm
            llm: openailike
            model: {CHAT_MODEL}
            api_base: {OLLAMA}/v1
            api_key: ollama
            is_chat_model: true
            temperature: 0.0
            max_tokens: 64
"""


def require_autorag_and_ollama():
    """Fail with an instruction, not a skip: whoever runs this wants to know if it works."""
    if find_spec("autorag") is None:
        pytest.fail("AutoRAG is not installed. Run: uv sync --extra autorag")
    try:
        with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=5) as reply:
            installed = {model["name"] for model in json.load(reply)["models"]}
    except OSError as error:
        pytest.fail(f"Ollama is not answering at {OLLAMA}. Start it first. ({error})")
    for model in (EMBEDDING_MODEL, CHAT_MODEL):
        if model not in installed and f"{model}:latest" not in installed:
            pytest.fail(f"Ollama does not have {model}. Run: ollama pull {model}")


@pytest.mark.autorag
def test_one_trial_writes_scores_and_answers(tmp_path):
    require_autorag_and_ollama()
    import pandas as pd
    from autorag.evaluator import Evaluator

    metadata = {"last_modified_datetime": datetime(2026, 1, 1), "prev_id": None, "next_id": None}
    pd.DataFrame(
        [{"doc_id": i, "contents": text, "metadata": metadata} for i, text in PASSAGES.items()]
    ).to_parquet(tmp_path / "corpus.parquet", index=False)
    pd.DataFrame(
        [
            {"qid": str(i), "query": q, "retrieval_gt": [[passage]], "generation_gt": [answer]}
            for i, (q, passage, answer) in enumerate(QUESTIONS)
        ]
    ).to_parquet(tmp_path / "qa.parquet", index=False)
    (tmp_path / "config.yaml").write_text(CONFIG, encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()

    Evaluator(
        str(tmp_path / "qa.parquet"), str(tmp_path / "corpus.parquet"), project_dir=str(project)
    ).start_trial(str(tmp_path / "config.yaml"), skip_validation=True)

    trial = project / "0"
    for step in ("lexical_retrieval", "semantic_retrieval", "hybrid_retrieval"):
        scores = pd.read_csv(trial / "retrieve" / step / "summary.csv")
        print(step, scores[["retrieval_recall", "retrieval_precision"]].to_dict("records"))
        assert len(scores) == 1, step
        # 4 of 5 questions find their passage; each returns 2 passages, so 4 of 10 are right.
        assert scores["retrieval_recall"][0] == pytest.approx(0.8), step
        assert scores["retrieval_precision"][0] == pytest.approx(0.4), step

    hybrid = pd.read_csv(trial / "retrieve" / "hybrid_retrieval" / "summary.csv")
    assert "'weight': 0.7" in hybrid["module_params"][0]

    answers = pd.read_parquet(trial / "answer" / "generator" / "0.parquet")["generated_texts"]
    print(answers.tolist())
    assert len(answers) == len(QUESTIONS)
    # The last question has a wrong answer key on purpose, so its wording is not checked.
    for answer, expected in zip(answers, ["27", "Thursday", "Kestrel", "Copper Room"]):
        assert expected in answer
