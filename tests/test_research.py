"""Testes do pesquisador (tools/research.py) e da generalização do worldbuild.

    python3 -m unittest discover -s tests -v

Tudo roda sem rede: o Wikidata é substituído por respostas de um país fictício
(tests/fixtures/testlandia.json), e a API da Claude por um servidor local que
imita o formato de resposta. Os testes verificam o NOSSO código — a forma das
requisições e o tratamento das respostas — não o comportamento dos serviços reais.
"""

from __future__ import annotations

import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import research  # noqa: E402

FIXTURE = json.loads((REPO / "tests" / "fixtures" / "testlandia.json").read_text(encoding="utf-8"))
ENTITY = "http://www.wikidata.org/entity/"
QIDS = {"country", "child", "city", "anc", "parent", "type"}


def binding(row: dict) -> dict:
    return {k: {"type": "uri" if k in QIDS else "literal",
                "value": ENTITY + v if k in QIDS else v} for k, v in row.items()}


class FakeWikidata:
    """Responde às consultas pela marca `# city-searcher: <tipo>` e pelos VALUES."""

    def __init__(self):
        self.hits = self.misses = 0
        self.queries: list[str] = []

    def sparql(self, query: str) -> list[dict]:
        self.misses += 1
        self.queries.append(query)
        kind = re.search(r"# city-searcher: (\w+)", query).group(1)
        values = [re.findall(r"wd:(Q\d+)", v) for v in re.findall(r"VALUES \?\w+ \{([^}]*)\}", query)]
        if kind == "country":
            return [binding(r) for r in FIXTURE["country"]]
        if kind == "children":
            return [binding({"parent": p, **r}) for p in values[0]
                    for r in FIXTURE["children"].get(p, [])]
        if kind == "cities":
            return [binding(r) for r in FIXTURE["cities"]]
        if kind == "ancestors":
            cities, allowed = values
            return [binding({"city": c, "anc": a}) for c in cities
                    for a in FIXTURE["ancestors"].get(c, []) if a in allowed]
        raise AssertionError(kind)


class TestStructure(unittest.TestCase):
    def setUp(self):
        self.src = FakeWikidata()
        self.res = research.research_structure(self.src, "zz", depth=2, min_pop=100_000,
                                               settlement="Q15284", lang=None)
        self.gaz = research.to_gazetteer(self.res, "2026-01-01")
        self.by_name = {}
        for p in self.gaz["places"]:
            self.by_name.setdefault(p["name"], []).append(p)

    def test_levels_named_by_most_common_type(self):
        self.assertEqual(self.gaz["country"]["levels"], ["região administrativa", "província", "cidade"])
        self.assertEqual(self.gaz["country"]["wikidata"], "Q900")
        self.assertEqual(self.gaz["country"]["name"], "Testlândia")

    def test_language_comes_from_the_country(self):
        self.assertIn('"pt,en,mul"', self.src.queries[1])

    def test_tree_and_ids(self):
        porto = self.by_name["Porto Grande"][0]
        self.assertEqual(porto["id"], "zz.regiao-sul.provincia-do-porto.porto-grande")
        self.assertEqual(porto["parentId"], "zz.regiao-sul.provincia-do-porto")
        self.assertEqual(porto["level"], 2)
        self.assertEqual(porto["tier"], "generic")
        self.assertEqual(porto["coord"], [-12.9, -38.1])
        self.assertIsNone(self.by_name["Região Norte"][0]["parentId"])

    def test_population_takes_the_largest_value(self):
        self.assertEqual(self.by_name["Região Norte"][0]["population"], 1_250_000)

    def test_homonyms_in_same_parent_get_suffix(self):
        ids = sorted(p["id"] for p in self.by_name["São José"])
        self.assertEqual(ids, ["zz.regiao-norte.provincia-da-serra.sao-jose",
                               "zz.regiao-norte.provincia-da-serra.sao-jose-2"])

    def test_unattached_city_is_left_out_and_reported(self):
        self.assertNotIn("Cidade Perdida", self.by_name)
        self.assertEqual(self.res["unattached"], ["Q933"])
        report = research.write_report(self.res, self.gaz, None, self.src)
        self.assertIn("Cidade Perdida", report)

    def test_division_that_is_also_a_city_is_not_duplicated(self):
        self.assertEqual(len(self.by_name["Região Sul"]), 1)
        self.assertNotIn("tier", self.by_name["Região Sul"][0])

    def test_every_parent_exists(self):
        ids = {p["id"] for p in self.gaz["places"]}
        for p in self.gaz["places"]:
            self.assertTrue(p["parentId"] is None or p["parentId"] in ids, p)


class TestEndToEnd(unittest.TestCase):
    """research -> promote -> worldbuild, numa cópia descartável do repositório."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for d in ("tools", "gazetteer", "archetypes", "dossiers", "lenses"):
            shutil.copytree(REPO / d, self.tmp / d)
        self.old_root, research.ROOT = research.ROOT, self.tmp

    def tearDown(self):
        research.ROOT = self.old_root
        shutil.rmtree(self.tmp)

    def test_research_promote_build(self):
        src = FakeWikidata()
        self.assertEqual(research.main(["zz"], source=src), 0)
        # por padrão, cidade = município (Q15284), não Q515
        cities_query = next(q for q in src.queries if "# city-searcher: cities" in q)
        self.assertIn("wdt:P279* wd:Q15284 .", cities_query)
        self.assertTrue((self.tmp / "research/zz/gazetteer.draft.json").exists())
        self.assertTrue((self.tmp / "research/zz/report.md").exists())
        report = (self.tmp / "research/zz/report.md").read_text(encoding="utf-8")
        self.assertIn("## Pontos para revisar (", report)
        self.assertNotIn("Pontos para revisar (0)", report)

        (self.tmp / "research/zz/corrections.json").write_text(json.dumps({
            "remove": [{"id": "Q904", "why": "não é região"}, {"id": "Q937", "why": "é município"}],
            "add": [{"name": "Província da Ilha", "parent": "Q905", "why": "província única"}],
            "accept": [{"id": "Q933", "why": "fora do escopo"}],
        }), encoding="utf-8")
        self.assertEqual(research.main(["zz"], source=FakeWikidata()), 0)
        report = (self.tmp / "research/zz/report.md").read_text(encoding="utf-8")
        self.assertIn("## Correções aplicadas (3)", report)
        self.assertIn("## Pontos para revisar (0)", report)

        (self.tmp / "research/zz/corrections.json").write_text(
            json.dumps({"remove": [{"id": "Q904"}]}), encoding="utf-8")
        self.assertEqual(research.main(["zz"], source=FakeWikidata()), 1)   # sem why: recusa
        (self.tmp / "research/zz/corrections.json").unlink()
        self.assertEqual(research.main(["zz"], source=FakeWikidata()), 0)
        self.assertEqual(research.main(["zz", "--promote"]), 0)
        self.assertNotIn("RASCUNHO", (self.tmp / "gazetteer/zz.json").read_text(encoding="utf-8"))
        # não sobrescreve pesquisa revisada
        self.assertEqual(research.main(["zz", "--promote"]), 2)

        run = subprocess.run([sys.executable, str(self.tmp / "tools/worldbuild.py")],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("br:", run.stdout)
        self.assertIn("zz:", run.stdout)
        world = json.loads((self.tmp / "build/zz/world.json").read_text(encoding="utf-8"))
        # 3 níveis até a cidade: região, sub-região (província), cidade — e não os 4 do Brasil
        self.assertEqual(world["levelNames"], ["region", "subregion", "city", "district", "venue"])
        kinds = {n["name"]: n["kind"] for n in world["nodes"].values()}
        self.assertEqual(kinds["Região Norte"], "region")
        self.assertEqual(kinds["Província do Rio"], "subregion")
        self.assertEqual(kinds["Porto Grande"], "city")
        self.assertEqual(world["report"]["errors"], [])
        # a lente do Brasileirão não vaza para outro país
        self.assertEqual(world["lenses"], {})
        self.assertTrue((self.tmp / "build/index.html").exists())

    def test_unknown_country_points_to_the_researcher(self):
        run = subprocess.run([sys.executable, str(self.tmp / "tools/worldbuild.py"), "--country", "xy"],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn("tools/research.py xy", run.stderr)


class TestReview(unittest.TestCase):
    """Detecção de anomalias e correções declaradas (research/<país>/corrections.json)."""

    LEVELS = ["região administrativa", "província", "cidade"]

    def fresh(self):
        return research.research_structure(FakeWikidata(), "zz", 2, 100_000, "Q15284", None)

    def review(self, res, corr=None):
        applied = research.apply_corrections(res, corr or {})
        moves = research.descend_single_child(res)
        accepted = {a["id"]: a["why"] for a in (corr or {}).get("accept", [])}
        anomalies = research.find_anomalies(res, research.level_names_for(res), accepted)
        return applied, moves, anomalies

    def test_detects_what_real_data_gets_wrong(self):
        _, moves, anomalies = self.review(self.fresh())
        found = {(a["name"], a["kind"]) for a in anomalies}
        self.assertIn(("Zona Especial", "tipo"), found)
        self.assertIn(("Zona Especial", "sem-filhos"), found)
        self.assertIn(("Região Ilha", "sem-filhos"), found)
        self.assertIn(("Porto Ilha", "pulou-nivel"), found)
        vila = next(a for a in anomalies if a["name"] == "Vila Nova")
        self.assertIn("parece ser do nível 2 (cidade)", vila["message"])
        # região com uma só província: a cidade desce sozinha, sem virar anomalia
        self.assertIn({"city": "Leste", "from": "Região Leste", "to": "Província do Leste"}, moves)
        self.assertNotIn("Leste", {a["name"] for a in anomalies})

    def test_corrections_close_every_point(self):
        res = self.fresh()
        corr = {
            "remove": [{"id": "Q904", "why": "não é região administrativa"},
                       {"id": "Q937", "why": "é município, não província"}],
            "add": [{"name": "Província da Ilha", "parent": "Q905", "why": "região de província única"}],
            "reparent": [{"id": "Q933", "parent": "Q912", "why": "fica na Serra"}],
            "rename": [{"id": "Q931", "name": "Porto Grande do Sul", "why": "nome oficial"}],
        }
        applied, moves, anomalies = self.review(res, corr)
        self.assertEqual([a["verb"] for a in applied], ["remove", "remove", "add", "reparent", "rename"])
        self.assertEqual([a for a in anomalies if "accepted" not in a], [])
        # o município removido como província volta como cidade, na província certa
        self.assertEqual(res["cities"]["Q937"].parent, "Q911")
        self.assertIn("Q937", {q for q in res["cities"]})
        # a cidade presa na Ilha desce para a província criada
        self.assertIn({"city": "Porto Ilha", "from": "Região Ilha", "to": "Província da Ilha"}, moves)
        self.assertEqual(res["unattached"], [])

        gaz = research.to_gazetteer(res, "2026-01-01", anomalies)
        by = {p["name"]: p for p in gaz["places"]}
        self.assertNotIn("Zona Especial", by)
        self.assertEqual(by["Vila Nova"]["level"], 2)
        self.assertIn("restaurada como cidade", by["Vila Nova"]["note"])
        self.assertNotIn("wikidata", by["Província da Ilha"])          # nó local, sem QID inventado
        self.assertEqual(by["Porto Ilha"]["parentId"], by["Província da Ilha"]["id"])
        self.assertTrue(all("review" not in p for p in gaz["places"]))

    def test_accept_keeps_a_point_without_changing_data(self):
        res = self.fresh()
        _, _, anomalies = self.review(res, {"accept": [{"id": "Q905", "why": "ilha sem províncias"}]})
        ilha = next(a for a in anomalies if a["id"] == "Q905")
        self.assertEqual(ilha["accepted"], "ilha sem províncias")
        gaz = research.to_gazetteer(res, "2026-01-01", anomalies)
        by = {p["name"]: p for p in gaz["places"]}
        self.assertNotIn("review", by["Região Ilha"])
        self.assertIn("review", by["Zona Especial"])

    def test_every_correction_needs_a_reason_and_a_real_target(self):
        with self.assertRaises(research.CorrectionError):
            research.apply_corrections(self.fresh(), {"remove": [{"id": "Q904"}]})
        with self.assertRaises(research.CorrectionError):
            research.apply_corrections(self.fresh(), {"add": [{"name": "X", "parent": "Q999", "why": "x"}]})
        with self.assertRaises(research.CorrectionError):
            research.apply_corrections(self.fresh(), {"reparent": [{"id": "Q941", "parent": "Q911", "why": "x"}]})


class _Stub(http.server.BaseHTTPRequestHandler):
    """Servidor HTTP local que guarda as requisições e devolve respostas prontas."""
    responses: list = []
    seen: list = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8")
        type(self).seen.append({"path": self.path, "headers": dict(self.headers), "body": body})
        status, headers, payload = type(self).responses.pop(0)
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Type", "application/json")
        data = json.dumps(payload).encode("utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def serve(responses: list):
    handler = type("H", (_Stub,), {"responses": list(responses), "seen": []})
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, handler


class TestWikidataHttp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        os.environ["NO_PROXY"] = "127.0.0.1,localhost"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_post_retry_cache_and_offline(self):
        ok = {"head": {"vars": ["x"]}, "results": {"bindings": [{"x": {"type": "literal", "value": "1"}}]}}
        srv, h = serve([(429, {"Retry-After": "0"}, {}), (200, {}, ok)])
        try:
            src = research.WikidataSource(self.tmp, endpoint=f"http://127.0.0.1:{srv.server_port}/sparql",
                                          pause=0)
            rows = src.sparql("# city-searcher: country\nSELECT ?x WHERE {}")
        finally:
            srv.shutdown(); srv.server_close()
        self.assertEqual(rows[0]["x"]["value"], "1")
        self.assertEqual(len(h.seen), 2)                         # 429, depois sucesso
        self.assertTrue(h.seen[1]["headers"]["User-Agent"].startswith("CitySearcher/"))
        self.assertIn("query=%23+city-searcher", h.seen[1]["body"])
        self.assertEqual(len(list(self.tmp.glob("*.json"))), 1)  # resposta guardada

        offline = research.WikidataSource(self.tmp, offline=True)
        self.assertEqual(offline.sparql("# city-searcher: country\nSELECT ?x WHERE {}"), rows)
        with self.assertRaises(research.SourceError):
            offline.sparql("# outra consulta sem cache")


class TestInterpret(unittest.TestCase):
    def setUp(self):
        os.environ["NO_PROXY"] = "127.0.0.1,localhost"
        src = FakeWikidata()
        res = research.research_structure(src, "zz", 2, 100_000, "Q515", None)
        self.gaz = research.to_gazetteer(res, "2026-01-01")

    def test_request_shape_and_suggestions(self):
        import anthropic
        suggestions = {"suggestions": [
            {"unitId": "zz.regiao-norte.provincia-do-rio", "decision": "reuse",
             "archetypeId": "chapada-serrana", "baseArchetypeId": "chapada-serrana",
             "confidence": "medium", "rationale": "serra com turismo de natureza."},
            {"unitId": "zz.regiao-norte.provincia-da-serra", "decision": "reuse",
             "archetypeId": "arquetipo-que-nao-existe", "baseArchetypeId": "arquetipo-que-nao-existe",
             "confidence": "low", "rationale": "x."},
            {"unitId": "zz.regiao-sul.provincia-do-porto", "decision": "variant",
             "archetypeId": "metropolitana-portuaria-sul", "baseArchetypeId": "metropolitana-nordestina-litoral",
             "confidence": "high", "rationale": "metrópole portuária."},
        ]}
        message = {"id": "msg_test", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
                   "content": [{"type": "text", "text": json.dumps(suggestions)}],
                   "stop_reason": "end_turn", "stop_sequence": None,
                   "usage": {"input_tokens": 10, "output_tokens": 10}}
        srv, h = serve([(200, {}, message)])
        try:
            client = anthropic.Anthropic(api_key="test", base_url=f"http://127.0.0.1:{srv.server_port}",
                                         max_retries=0)
            interp = research.interpret(self.gaz, grain_level=1, client=client)
        finally:
            srv.shutdown(); srv.server_close()

        sent = json.loads(h.seen[0]["body"])
        self.assertEqual(sent["model"], "claude-opus-5-6")
        self.assertEqual(sent["fallbacks"], "default")
        self.assertEqual(sent["output_config"]["effort"], "high")
        self.assertEqual(sent["output_config"]["format"]["type"], "json_schema")
        self.assertIn("server-side-fallback-2026-07-01", h.seen[0]["headers"].get("anthropic-beta", ""))
        payload = json.loads(sent["messages"][0]["content"])
        self.assertEqual(len(payload["places"]), 5)              # tudo que está no nível 1
        self.assertIn("chapada-serrana", {a["id"] for a in payload["archetype_library"]})

        by_unit = {s["unitId"]: s for s in interp["suggestions"]}
        self.assertEqual(by_unit["zz.regiao-norte.provincia-da-serra"]["decision"], "new")

        research.apply_interpretation(self.gaz, interp)
        places = {p["id"]: p for p in self.gaz["places"]}
        self.assertEqual(places["zz.regiao-norte.provincia-do-rio"]["archetypeId"], "chapada-serrana")
        porto = places["zz.regiao-sul.provincia-do-porto"]
        self.assertNotIn("archetypeId", porto)                   # variante não vira archetypeId
        self.assertEqual(porto["archetypeProposal"]["baseArchetypeId"], "metropolitana-nordestina-litoral")

    def test_refusal_is_not_used(self):
        import anthropic
        message = {"id": "msg_test", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
                   "content": [], "stop_reason": "refusal", "stop_sequence": None,
                   "stop_details": {"type": "refusal", "category": None, "explanation": "teste"},
                   "usage": {"input_tokens": 10, "output_tokens": 0}}
        srv, _ = serve([(200, {}, message)])
        try:
            client = anthropic.Anthropic(api_key="test", base_url=f"http://127.0.0.1:{srv.server_port}",
                                         max_retries=0)
            with self.assertRaises(SystemExit) as ctx:
                research.interpret(self.gaz, grain_level=1, client=client)
        finally:
            srv.shutdown(); srv.server_close()
        self.assertIn("refusal", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
