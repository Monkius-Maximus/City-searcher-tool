#!/usr/bin/env python3
"""
research — o pesquisador de localidades.

Recebe um país e devolve o rascunho da árvore de localidades no formato do
gazetteer, pronto para revisar no mapa:

    python3 tools/research.py es                 # rascunho em research/es/
    python3 tools/research.py es --interpret     # + sugestão de arquétipos (Claude)
    python3 tools/research.py es --promote       # rascunho -> gazetteer/es.json
    python3 tools/worldbuild.py --country es     # e o país aparece no mapa

Duas camadas, como no playbook:

  1. ESTRUTURA (passos 0-1 do playbook: divisões oficiais e níveis).
     Vem do Wikidata, de forma determinística: divisões administrativas, códigos
     ISO 3166-2, população, coordenadas e cidades acima de um limite de população.
     Nada aqui é inventado por modelo de linguagem — é o dado oficial, citável
     pelo QID de cada nó.

  2. INTERPRETAÇÃO (passos 2 e 5: grão cultural, reutilizar > variar > criar).
     Opcional (--interpret). Um modelo lê a biblioteca de arquétipos e sugere,
     para cada unidade do grão, se ela reutiliza um arquétipo existente, é uma
     variante ou pede um arquétipo novo. São SUGESTÕES: vão para o rascunho
     marcadas para revisão, nunca para o gazetteer direto.

Toda resposta do Wikidata fica em research/<país>/cache/. Com --offline o
pesquisador roda só a partir do cache, sem rede — a base para rodar "in loco".

A estrutura usa só a biblioteca padrão. A interpretação precisa do SDK oficial:
    pip install anthropic
    ant auth login        # ou defina ANTHROPIC_API_KEY
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(os.environ.get("CITY_SEARCHER_ROOT") or Path(__file__).resolve().parent.parent)

WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
# A política do Wikidata exige um User-Agent que identifique a ferramenta.
USER_AGENT = "CitySearcher/0.2 (place research tool; https://github.com/Monkius-Maximus/City-searcher-tool)"

INTERPRET_MODEL = "claude-opus-5-6"


# ─────────────────────────────────────────────────────────────────────────────
# utilidades
# ─────────────────────────────────────────────────────────────────────────────

_TRANSLIT = str.maketrans({"ø": "o", "ß": "ss", "ł": "l", "đ": "d", "æ": "ae", "œ": "oe",
                           "þ": "th", "ı": "i"})


def slug(text: str) -> str:
    """Nome em qualquer língua -> slug ASCII estável (mesma regra dos IDs do gazetteer)."""
    t = unicodedata.normalize("NFKD", text.lower().translate(_TRANSLIT))
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = re.sub(r"[^a-z0-9]+", "-", t)
    return re.sub(r"-{2,}", "-", t).strip("-") or "item"


def qid(uri: str) -> str:
    return uri.rsplit("/", 1)[-1]


def parse_point(wkt: str | None) -> list[float] | None:
    """'Point(-3.7 40.4)' -> [lat, lon]."""
    if not wkt:
        return None
    m = re.match(r"Point\(([-\d.eE]+) ([-\d.eE]+)\)", wkt)
    return [round(float(m.group(2)), 5), round(float(m.group(1)), 5)] if m else None


def val(row: dict, key: str) -> str | None:
    cell = row.get(key)
    return cell.get("value") if cell else None


# ─────────────────────────────────────────────────────────────────────────────
# fonte de dados: Wikidata (com cache em disco)
# ─────────────────────────────────────────────────────────────────────────────


class SourceError(RuntimeError):
    pass


class WikidataSource:
    """Consultas SPARQL ao Wikidata, cada resposta guardada em disco.

    O cache é a mesma coisa que torna a pesquisa reproduzível (a mesma consulta
    devolve a mesma resposta, mesmo que o Wikidata mude depois) e que permite
    rodar sem rede (--offline)."""

    def __init__(self, cache_dir: Path, offline: bool = False,
                 endpoint: str = WIKIDATA_SPARQL, pause: float = 0.3):
        self.cache_dir, self.offline, self.endpoint, self.pause = cache_dir, offline, endpoint, pause
        self.hits = self.misses = 0

    def sparql(self, query: str) -> list[dict]:
        key = hashlib.sha1(query.encode("utf-8")).hexdigest()[:20]
        path = self.cache_dir / f"{key}.json"
        if path.exists():
            self.hits += 1
            return json.loads(path.read_text(encoding="utf-8"))["results"]["bindings"]
        if self.offline:
            raise SourceError(f"--offline: consulta sem cache ({path.name}). "
                              "Rode uma vez com rede para preencher research/<país>/cache/.")
        self.misses += 1
        payload = self._post(query)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"query": query, **payload}, ensure_ascii=False), encoding="utf-8")
        time.sleep(self.pause)
        return payload["results"]["bindings"]

    def _post(self, query: str, attempts: int = 4) -> dict:
        body = urllib.parse.urlencode({"query": query, "format": "json"}).encode("utf-8")
        for attempt in range(attempts):
            req = urllib.request.Request(self.endpoint, data=body, method="POST", headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/sparql-results+json",
                "Content-Type": "application/x-www-form-urlencoded",
            })
            try:
                with urllib.request.urlopen(req, timeout=90) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                # 429 e 5xx são passageiros no Wikidata; respeita o Retry-After
                if e.code in (429, 500, 502, 503, 504) and attempt < attempts - 1:
                    wait = float(e.headers.get("Retry-After") or 2 ** (attempt + 1))
                    time.sleep(min(wait, 60))
                    continue
                raise SourceError(f"Wikidata respondeu {e.code}: {e.read()[:300]!r}") from e
            except urllib.error.URLError as e:
                if attempt < attempts - 1:
                    time.sleep(2 ** (attempt + 1))
                    continue
                raise SourceError(f"sem conexão com {self.endpoint}: {e.reason}") from e
        raise SourceError("tentativas esgotadas")


# Cada consulta começa com um comentário que diz o que ela é. O SPARQL ignora
# comentários; os testes usam a marca para servir respostas de exemplo.

def q_country(cc: str, langs: str) -> str:
    return f"""# city-searcher: country
SELECT ?country ?countryLabel ?langcode WHERE {{
  ?country wdt:P297 "{cc.upper()}" .
  OPTIONAL {{ ?country wdt:P37 ?lang . ?lang wdt:P218 ?langcode . }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "{langs}". }}
}}"""


def q_children(parent_qids: list[str], langs: str) -> str:
    values = " ".join(f"wd:{q}" for q in parent_qids)
    return f"""# city-searcher: children
SELECT ?parent ?child ?childLabel ?iso ?pop ?coord ?type ?typeLabel WHERE {{
  VALUES ?parent {{ {values} }}
  ?parent p:P150 ?st . ?st ps:P150 ?child .
  FILTER NOT EXISTS {{ ?st pq:P582 [] }}
  FILTER NOT EXISTS {{ ?child wdt:P576 [] }}
  OPTIONAL {{ ?child wdt:P300 ?iso }}
  OPTIONAL {{ ?child wdt:P1082 ?pop }}
  OPTIONAL {{ ?child wdt:P625 ?coord }}
  OPTIONAL {{ ?child wdt:P31 ?type }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "{langs}". }}
}}"""


def q_cities(country_qid: str, min_pop: int, settlement: str, langs: str) -> str:
    return f"""# city-searcher: cities
SELECT ?city ?cityLabel ?pop ?coord ?type ?typeLabel WHERE {{
  ?city wdt:P17 wd:{country_qid} ; wdt:P1082 ?pop .
  FILTER(?pop >= {min_pop})
  ?city wdt:P31/wdt:P279* wd:{settlement} .
  FILTER NOT EXISTS {{ ?city wdt:P576 [] }}
  OPTIONAL {{ ?city wdt:P625 ?coord }}
  OPTIONAL {{ ?city wdt:P31 ?type }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "{langs}". }}
}}"""


def q_ancestors(city_qids: list[str], admin_qids: list[str]) -> str:
    return f"""# city-searcher: ancestors
SELECT ?city ?anc WHERE {{
  VALUES ?city {{ {" ".join(f"wd:{q}" for q in city_qids)} }}
  VALUES ?anc {{ {" ".join(f"wd:{q}" for q in admin_qids)} }}
  ?city wdt:P131+ ?anc .
}}"""


def chunks(seq: list, n: int):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


# ─────────────────────────────────────────────────────────────────────────────
# estrutura: do Wikidata ao rascunho do gazetteer
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class Unit:
    qid: str
    name: str
    level: int
    parent: str | None                       # QID do pai; None = raiz
    iso: str | None = None
    population: int | None = None
    coord: list[float] | None = None
    types: Counter = field(default_factory=Counter)
    note: str | None = None                  # por que este nó foi corrigido à mão


def aggregate(rows: list[dict], key: str) -> dict[str, dict]:
    """Uma linha por combinação de valores -> um registro por entidade.
    População: o maior valor (aproximação; o Wikidata guarda séries)."""
    out: dict[str, dict] = {}
    for r in rows:
        q = qid(val(r, key))
        e = out.setdefault(q, {"name": val(r, key + "Label") or q, "parents": set(),
                               "iso": None, "pop": None, "coord": None, "types": Counter()})
        if val(r, "parent"):
            e["parents"].add(qid(val(r, "parent")))
        e["iso"] = e["iso"] or val(r, "iso")
        p = val(r, "pop")
        if p:
            try:
                e["pop"] = max(e["pop"] or 0, int(float(p)))
            except ValueError:
                pass
        e["coord"] = e["coord"] or parse_point(val(r, "coord"))
        if val(r, "typeLabel"):
            e["types"][val(r, "typeLabel")] += 1
    return out


def research_structure(src, cc: str, depth: int, min_pop: int, settlement: str,
                       lang: str | None) -> dict:
    """Divisões administrativas até `depth` níveis + cidades acima de `min_pop`."""
    rows = src.sparql(q_country(cc, (lang or "en") + ",en,mul"))
    if not rows:
        raise SourceError(f"nenhum país com código ISO 3166-1 '{cc.upper()}' no Wikidata")
    country_qid = qid(val(rows[0], "country"))
    lang = lang or val(rows[0], "langcode") or "en"
    langs = f"{lang},en,mul"
    country_name = val(src.sparql(q_country(cc, langs))[0], "countryLabel")

    units: dict[str, Unit] = {}
    frontier = [country_qid]
    for level in range(depth):
        found: dict[str, dict] = {}
        for part in chunks(frontier, 40):
            for q, e in aggregate(src.sparql(q_children(part, langs)), "child").items():
                if q in units or q == country_qid:
                    continue
                f = found.setdefault(q, e)
                if f is not e:
                    f["parents"] |= e["parents"]
        for q, e in found.items():
            parent = sorted(e["parents"])[0] if e["parents"] else None
            units[q] = Unit(q, e["name"], level, None if parent == country_qid else parent,
                            e["iso"], e["pop"], e["coord"], e["types"])
        frontier = sorted(found)
        if not frontier:
            break

    admin_depth = 1 + max((u.level for u in units.values()), default=-1)
    cities: dict[str, Unit] = {}
    # Cidade que também aparece como divisão (uma cidade autônoma, ou um município
    # que o Wikidata pôs no lugar de uma província) não vira cidade agora, mas fica
    # guardada: se uma correção remover a divisão, ela volta como cidade.
    shadowed: dict[str, Unit] = {}
    for q, e in aggregate(src.sparql(q_cities(country_qid, min_pop, settlement, langs)), "city").items():
        u = Unit(q, e["name"], admin_depth, None, None, e["pop"], e["coord"], e["types"])
        (shadowed if q in units else cities)[q] = u

    unattached = []
    if (cities or shadowed) and units:
        level_of = {q: u.level for q, u in units.items()}
        best: dict[str, str] = {}
        for part in chunks(sorted(cities) + sorted(shadowed), 50):
            for r in src.sparql(q_ancestors(part, sorted(units))):
                c, a = qid(val(r, "city")), qid(val(r, "anc"))
                if c != a and (c not in best or level_of[a] > level_of[best[c]]):
                    best[c] = a
        for q, c in list(cities.items()) + list(shadowed.items()):
            c.parent = best.get(q)
            if c.parent is None and q in cities:
                unattached.append(q)

    return {"country": {"qid": country_qid, "name": country_name, "code": cc.upper(), "lang": lang},
            "admin_depth": admin_depth, "units": units, "cities": cities, "shadowed": shadowed,
            "unattached": unattached, "min_pop": min_pop}


# ─────────────────────────────────────────────────────────────────────────────
# revisão: correções declaradas e detecção de anomalias
#
# O Wikidata é editado por voluntários, e a hierarquia administrativa de um
# país pode vir com itens a mais, a menos ou no nível errado. Em vez de editar
# o rascunho à mão (e perder tudo na próxima pesquisa), as correções vivem em
# research/<país>/corrections.json e são reaplicadas a cada rodada. Cada uma
# exige um "why": a revisão humana do playbook fica registrada e auditável.
# ─────────────────────────────────────────────────────────────────────────────


class CorrectionError(ValueError):
    pass


def descendants(units: dict[str, Unit], root: str) -> list[str]:
    out, stack = [], [root]
    while stack:
        cur = stack.pop()
        kids = [q for q, u in units.items() if u.parent == cur]
        out.extend(kids)
        stack.extend(kids)
    return out


def apply_corrections(res: dict, corr: dict) -> list[dict]:
    """Aplica remove / add / reparent / rename. Devolve o registro do que foi feito."""
    units, cities, shadowed = res["units"], res["cities"], res.setdefault("shadowed", {})
    log: list[dict] = []

    def need_why(entry: dict, verb: str) -> str:
        why = (entry.get("why") or "").strip()
        if not why:
            raise CorrectionError(f"{verb} de `{entry.get('id')}` sem `why`: toda correção precisa de motivo")
        return why

    def closest_surviving(q: str | None, removed: set[str], old_parent: dict[str, str | None]):
        while q in removed:
            q = old_parent.get(q)
        return q

    for e in corr.get("remove", []):
        why, q = need_why(e, "remove"), e["id"]
        if q not in units:
            raise CorrectionError(f"remove: `{q}` não é uma divisão do rascunho")
        gone = {q, *descendants(units, q)}
        old_parent = {k: units[k].parent for k in gone}
        name = units[q].name
        for k in gone:
            del units[k]
        for c in cities.values():
            if c.parent in gone:
                c.parent = closest_surviving(c.parent, gone, old_parent)
        if q in shadowed:                      # era uma cidade no lugar de uma divisão
            c = shadowed.pop(q)
            c.parent = closest_surviving(c.parent, gone, old_parent)
            c.note = f"restaurada como cidade: {why}"
            cities[q] = c
            if c.parent is None:
                res["unattached"].append(q)
        log.append({"verb": "remove", "id": q, "name": name, "why": why,
                    "detail": f"{len(gone) - 1} subdivisão(ões) junto" if len(gone) > 1 else ""})

    for e in corr.get("add", []):
        why = need_why(e, "add")
        q = e.get("wikidata") or ("local:" + slug(e["name"]))
        parent = e.get("parent")
        if parent is not None and parent not in units:
            raise CorrectionError(f"add `{e['name']}`: pai `{parent}` não existe")
        level = (units[parent].level + 1) if parent else 0
        if level >= res["admin_depth"]:
            raise CorrectionError(f"add `{e['name']}`: nível {level} passa do último nível administrativo")
        units[q] = Unit(q, e["name"], level, parent, e.get("iso"), e.get("population"),
                        e.get("coord"), Counter(), note=why)
        log.append({"verb": "add", "id": q, "name": e["name"], "why": why, "detail": ""})

    for e in corr.get("reparent", []):
        why, q, parent = need_why(e, "reparent"), e["id"], e["parent"]
        if parent not in units:
            raise CorrectionError(f"reparent `{q}`: pai `{parent}` não existe")
        if q in units:
            if units[parent].level != units[q].level - 1:
                raise CorrectionError(f"reparent `{q}`: o pai precisa estar um nível acima")
            node = units[q]
        elif q in cities:
            node = cities[q]
            if q in res["unattached"]:
                res["unattached"].remove(q)
        else:
            raise CorrectionError(f"reparent: `{q}` não está no rascunho")
        node.parent, node.note = parent, why
        log.append({"verb": "reparent", "id": q, "name": node.name, "why": why,
                    "detail": f"agora em {units[parent].name}"})

    for e in corr.get("rename", []):
        why, q = need_why(e, "rename"), e["id"]
        node = units.get(q) or cities.get(q)
        if not node:
            raise CorrectionError(f"rename: `{q}` não está no rascunho")
        log.append({"verb": "rename", "id": q, "name": node.name, "why": why,
                    "detail": f"agora {e['name']}"})
        node.name = e["name"]
    return log


def descend_single_child(res: dict) -> list[dict]:
    """Cidade ligada acima do último nível administrativo desce enquanto a
    divisão tiver um único filho. Ex.: a Comunidad de Madrid tem uma só
    província, então Madrid pertence à Provincia de Madrid."""
    units, last = res["units"], res["admin_depth"] - 1
    kids: dict[str | None, list[str]] = defaultdict(list)
    for q, u in units.items():
        kids[u.parent].append(q)
    moves = []
    for c in res["cities"].values():
        start = c.parent
        while c.parent in units and units[c.parent].level < last and len(kids[c.parent]) == 1:
            c.parent = kids[c.parent][0]
        if c.parent != start:
            moves.append({"city": c.name, "from": units[start].name, "to": units[c.parent].name})
    return moves


def find_anomalies(res: dict, levels: list[str], accepted: dict[str, str]) -> list[dict]:
    """Pontos que parecem errados na hierarquia. Não corrige nada: aponta."""
    units, cities, last = res["units"], res["cities"], res["admin_depth"] - 1
    label_level = {lab: i for i, lab in enumerate(levels)}
    has_kids = {u.parent for u in units.values()}
    by_level: dict[int, list[Unit]] = defaultdict(list)
    for u in units.values():
        by_level[u.level].append(u)

    found = []
    for u in sorted(units.values(), key=lambda u: (u.level, u.name)):
        if u.note:                             # nó criado ou mexido por correção
            continue
        if u.types and levels[u.level] not in u.types:
            other = sorted(label_level[t] for t in u.types if t in label_level and label_level[t] != u.level)
            msg = (f"tipo '{', '.join(t for t, _ in u.types.most_common(2))}' não é '{levels[u.level]}'"
                   + (f" — parece ser do nível {other[0]} ({levels[other[0]]})" if other else ""))
            found.append({"id": u.qid, "name": u.name, "kind": "tipo", "message": msg})
        if u.level < last and u.qid not in has_kids:
            siblings = by_level[u.level]
            if sum(1 for s in siblings if s.qid in has_kids) * 2 >= len(siblings):
                found.append({"id": u.qid, "name": u.name, "kind": "sem-filhos",
                              "message": f"nenhuma subdivisão no nível {u.level + 1} "
                                         f"({levels[u.level + 1]}), ao contrário das vizinhas"})
    for c in sorted(cities.values(), key=lambda c: c.name):
        if c.parent in units and units[c.parent].level < last and not c.note:
            found.append({"id": c.qid, "name": c.name, "kind": "pulou-nivel",
                          "message": f"ligada direto a {units[c.parent].name} (nível "
                                     f"{units[c.parent].level}), sem {levels[last]}"})
    for f in found:
        if f["id"] in accepted:
            f["accepted"] = accepted[f["id"]]
    return found


def level_label(units: list[Unit], fallback: str) -> str:
    """Nome do nível = o tipo (P31) mais comum entre as unidades dele."""
    c = Counter()
    for u in units:
        c.update(u.types)
    return c.most_common(1)[0][0] if c else fallback


def level_names_for(res: dict) -> list[str]:
    by_level: dict[int, list[Unit]] = defaultdict(list)
    for u in res["units"].values():
        by_level[u.level].append(u)
    levels = [level_label(by_level[i], f"nível {i}") for i in range(res["admin_depth"])]
    levels.append(level_label(list(res["cities"].values()), "cidade"))
    return levels


def to_gazetteer(res: dict, today: str, anomalies: list[dict] | None = None) -> dict:
    """Rascunho no formato exato de gazetteer/<país>.json."""
    cc = res["country"]["code"].lower()
    units, cities, depth = res["units"], res["cities"], res["admin_depth"]
    levels = level_names_for(res)

    ids: dict[str, str] = {}
    taken: set[str] = set()

    def make_id(u: Unit) -> str:
        base = (ids[u.parent] if u.parent in ids else cc) + "." + slug(u.name)
        nid, i = base, 2
        while nid in taken:
            nid, i = f"{base}-{i}", i + 1
        taken.add(nid)
        ids[u.qid] = nid
        return nid

    places = []
    ordered = sorted(units.values(), key=lambda u: (u.level, u.name))
    for u in ordered + sorted(cities.values(), key=lambda u: (-(u.population or 0), u.name)):
        # cidade sem divisão conhecida fica de fora (o relatório lista); só num
        # país sem divisões (--depth 0) as cidades são as próprias raízes
        if u.qid in cities and units and u.parent not in ids:
            continue
        p = {"id": make_id(u), "level": u.level, "parentId": ids.get(u.parent), "name": u.name}
        if not u.qid.startswith("local:"):
            p["wikidata"] = u.qid
        if u.iso:
            p["iso"] = u.iso
        if u.population:
            p["population"] = u.population
        if u.coord:
            p["coord"] = u.coord
        if u.qid in cities:
            p["tier"] = "generic"
        if u.note:
            p["note"] = u.note
        review = [a["message"] for a in (anomalies or []) if a["id"] == u.qid and "accepted" not in a]
        if review:
            p["review"] = review
        places.append(p)

    return {
        "country": {"code": res["country"]["code"], "name": res["country"]["name"],
                    "levels": levels, "wikidata": res["country"]["qid"]},
        "source": (f"Wikidata, consultado em {today} por tools/research.py — RASCUNHO: "
                   f"revise níveis, cidades e arquétipos antes de promover"),
        "places": places,
        "notes": [
            f"Divisões administrativas: {depth} nível(is) a partir das relações P150 vigentes.",
            f"Cidades: população >= {res['min_pop']:,}".replace(",", ".")
            + "; ligadas à divisão mais profunda que as contém (P131).",
            "Os níveis foram nomeados pelo tipo (P31) mais comum de cada nível — renomeie à vontade.",
        ],
    }


def write_report(res: dict, gaz: dict, interp: dict | None, src) -> str:
    units, cities = res["units"], res["cities"]
    by_level = defaultdict(list)
    for u in units.values():
        by_level[u.level].append(u)
    L = [f"# Pesquisa: {gaz['country']['name']} ({gaz['country']['code']})\n",
         f"Fonte: Wikidata ({gaz['country']['wikidata']}). Consultas: {src.misses} na rede, "
         f"{src.hits} do cache.\n", "## Estrutura encontrada\n",
         "| Nível | Nome sugerido | Unidades | Sem população | Sem coordenada |",
         "|---|---|---|---|---|"]
    for i, name in enumerate(gaz["country"]["levels"][:-1]):
        us = by_level[i]
        L.append(f"| {i} | {name} | {len(us)} | {sum(1 for u in us if not u.population)} "
                 f"| {sum(1 for u in us if not u.coord)} |")
    L.append(f"| {res['admin_depth']} | {gaz['country']['levels'][-1]} (cidades) | {len(cities)} "
             f"| — | {sum(1 for c in cities.values() if not c.coord)} |")

    L.append("\n## Confira os tipos de cada nível\n")
    L.append("Se um nível mistura tipos muito diferentes, a hierarquia do Wikidata para este "
             "país pode não ser a oficial — compare com o órgão de estatística (playbook, passo 0).\n")
    for i in range(res["admin_depth"]):
        c = Counter()
        for u in by_level[i]:
            c.update(u.types)
        L.append(f"- **nível {i}**: " + ", ".join(f"{t} ({n})" for t, n in c.most_common(5)))

    rv = res.get("review") or {}
    if rv.get("applied"):
        L.append(f"\n## Correções aplicadas ({len(rv['applied'])})\n")
        L.append("De `corrections.json`, reaplicadas a cada pesquisa:\n")
        for a in rv["applied"]:
            extra = f" — {a['detail']}" if a["detail"] else ""
            L.append(f"- **{a['verb']}** {a['name']} (`{a['id']}`){extra}. {a['why']}")
    if rv.get("moves"):
        L.append(f"\n## Cidades movidas para a única subdivisão ({len(rv['moves'])})\n")
        L.append("Estavam ligadas a uma divisão que tem uma só subdivisão; foram para ela.\n")
        L.extend(f"- {m['city']}: {m['from']} → {m['to']}" for m in rv["moves"])
    anomalies = rv.get("anomalies") or []
    open_ = [a for a in anomalies if "accepted" not in a]
    L.append(f"\n## Pontos para revisar ({len(open_)})\n")
    if open_:
        L.append("Detectados automaticamente. Para cada um: corrija em `corrections.json` "
                 "(`remove`, `add`, `reparent`, `rename`) ou aceite como está (`accept`), "
                 "sempre com `why`.\n")
        L.extend(f"- **{a['name']}** (`{a['id']}`, {a['kind']}): {a['message']}" for a in open_)
    else:
        L.append("_nenhum ponto em aberto_")
    accepted = [a for a in anomalies if "accepted" in a]
    if accepted:
        L.append(f"\n### Aceitos como estão ({len(accepted)})\n")
        L.extend(f"- {a['name']} ({a['kind']}): {a['accepted']}" for a in accepted)

    top = sorted(cities.values(), key=lambda c: -(c.population or 0))[:15]
    if top:
        L.append("\n## Maiores cidades encontradas\n")
        L.extend(f"- {c.name} — {c.population:,}".replace(",", ".") for c in top)
    if res["unattached"]:
        L.append(f"\n## Cidades sem divisão encontrada ({len(res['unattached'])})\n")
        L.append("Ficaram fora do rascunho. Ligue-as à mão no gazetteer, se forem relevantes:\n")
        L.extend(f"- {cities[q].name} (`{q}`)" for q in res["unattached"])

    if interp:
        L.append(f"\n## Interpretação ({interp['model']}) — sugestões, não decisões\n")
        L.append("| Unidade | Decisão | Arquétipo | Confiança | Justificativa |")
        L.append("|---|---|---|---|---|")
        for s in interp["suggestions"]:
            L.append(f"| {s['unitName']} | {s['decision']} | `{s['archetypeId']}` | "
                     f"{s['confidence']} | {s['rationale']} |")
        new = sorted({s["archetypeId"] for s in interp["suggestions"] if s["decision"] != "reuse"})
        if new:
            L.append(f"\nArquétipos a escrever (variantes ou novos): {', '.join(f'`{a}`' for a in new)}. "
                     "Use `archetypes/_template.md`.")

    L.append("\n## Próximos passos (playbook)\n")
    L.append("1. Revise este rascunho: níveis, nomes, cidades faltando ou sobrando.")
    if not interp:
        L.append("2. Rode com `--interpret` para sugerir arquétipos (passos 2 e 5), "
                 "ou declare `archetypeId` à mão nas unidades do grão cultural.")
    L.append("3. `python3 tools/research.py {0} --promote` e depois "
             "`python3 tools/worldbuild.py --country {0}`.".format(gaz["country"]["code"].lower()))
    L.append("4. Abra `build/{0}/mapper.html`, ajuste as zonas e construa os mapas internos.".format(
        gaz["country"]["code"].lower()))
    L.append("5. Lente do projeto (ex.: clubes da liga) e dossiês das cidades hero — passos 3, 4 e 6.")
    return "\n".join(L) + "\n"


# ─────────────────────────────────────────────────────────────────────────────
# interpretação: grão cultural e arquétipos (Claude)
# ─────────────────────────────────────────────────────────────────────────────

SUGGESTION_SCHEMA = {
    "type": "object",
    "properties": {
        "suggestions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "unitId": {"type": "string"},
                    "decision": {"type": "string", "enum": ["reuse", "variant", "new"]},
                    "archetypeId": {"type": "string"},
                    "baseArchetypeId": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
                    "rationale": {"type": "string"},
                },
                "required": ["unitId", "decision", "archetypeId", "baseArchetypeId",
                             "confidence", "rationale"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["suggestions"],
    "additionalProperties": False,
}

INTERPRET_SYSTEM = """You assign cultural archetypes to places for a game-map content system.

The rules come from the project's playbook:
- Archetypes are cultural kits (landscape, architecture, palette, soundscape, economy) that cross administrative borders. Many places share one archetype; that reuse is the point of the system.
- For each place, decide in this order: reuse an existing archetype when its identity genuinely fits; propose a variant when the place shares an archetype's culture but inverts one or two fundamentals; propose a new archetype only when visual kit, economy and culture all differ.
- Describe living, present-day places. Avoid colonial framing, poverty-as-danger framing, or treating religious ceremonies as spectacle.

Answer for every place you are given. For "reuse", archetypeId is an id from the library and baseArchetypeId is the same id. For "variant", archetypeId is a new lowercase-hyphenated id and baseArchetypeId is the library id it varies. For "new", archetypeId is a new lowercase-hyphenated id and baseArchetypeId is an empty string. Rationale: one or two sentences, in Portuguese."""


def archetype_library() -> list[dict]:
    lib = []
    for path in sorted((ROOT / "archetypes").glob("*.md")):
        if path.stem.startswith("_"):
            continue
        raw = path.read_text(encoding="utf-8")
        ident = re.search(r"\*\*Identity:\*\*\s*(.+)", raw)
        sig = re.search(r"[Bb]ird's-eye signature:\s*(.+)", raw)
        lib.append({"id": path.stem,
                    "identity": (ident.group(1).strip() if ident else "")[:600],
                    "signature": (sig.group(1).strip() if sig else "")[:200]})
    return lib


def interpret(gaz: dict, grain_level: int, client=None) -> dict:
    """Sugere arquétipos para as unidades do grão cultural. Uma chamada só."""
    try:
        import anthropic
    except ImportError as e:
        raise SystemExit("--interpret precisa do SDK oficial: pip install anthropic") from e

    by_id = {p["id"]: p for p in gaz["places"]}
    targets = [p for p in gaz["places"] if p["level"] == grain_level]
    if not targets:
        raise SystemExit(f"nenhuma unidade no nível {grain_level} para interpretar")

    def describe(p: dict) -> dict:
        chain, cur = [], by_id.get(p.get("parentId"))
        while cur:
            chain.insert(0, cur["name"])
            cur = by_id.get(cur.get("parentId"))
        kids = [c["name"] for c in gaz["places"] if c.get("parentId") == p["id"]][:8]
        return {"unitId": p["id"], "name": p["name"], "within": " > ".join(chain),
                "population": p.get("population"), "largest_cities_inside": kids}

    payload = {"country": gaz["country"]["name"], "level": gaz["country"]["levels"][grain_level],
               "archetype_library": archetype_library(),
               "places": [describe(p) for p in targets]}

    client = client or anthropic.Anthropic()
    try:
        response = client.beta.messages.create(
            model=INTERPRET_MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "high",
                           "format": {"type": "json_schema", "schema": SUGGESTION_SCHEMA}},
            system=INTERPRET_SYSTEM,
            messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False, indent=1)}],
        )
    except anthropic.AuthenticationError:
        raise SystemExit("credenciais da Anthropic ausentes ou inválidas: rode `ant auth login` "
                         "ou defina ANTHROPIC_API_KEY")
    except anthropic.RateLimitError:
        raise SystemExit("limite de requisições da API atingido; tente de novo em alguns minutos")
    except anthropic.APIStatusError as e:
        raise SystemExit(f"API respondeu {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        raise SystemExit("sem conexão com a API da Anthropic")

    if response.stop_reason != "end_turn":
        detail = getattr(response.stop_details, "explanation", "") if response.stop_details else ""
        raise SystemExit(f"interpretação sem resultado utilizável: {response.stop_reason} {detail}".strip())
    text = next(b.text for b in reversed(response.content) if b.type == "text")
    suggestions = json.loads(text)["suggestions"]

    known = {a["id"] for a in payload["archetype_library"]}
    names = {p["id"]: p["name"] for p in targets}
    clean = []
    for s in suggestions:
        if s["unitId"] not in names:
            continue
        if s["decision"] == "reuse" and s["archetypeId"] not in known:
            s["decision"] = "new"           # o modelo citou um arquétipo que não existe
        s["unitName"] = names[s["unitId"]]
        clean.append(s)
    return {"model": response.model, "grainLevel": grain_level, "suggestions": clean,
            "missing": sorted(set(names) - {s["unitId"] for s in clean})}


def apply_interpretation(gaz: dict, interp: dict) -> None:
    """Grava as sugestões no rascunho. Só `reuse` vira archetypeId (o arquivo
    existe); variante e novo ficam em `archetypeProposal` até alguém escrever
    o arquétipo — senão o worldbuild acusaria arquétipo inexistente."""
    by_id = {p["id"]: p for p in gaz["places"]}
    for s in interp["suggestions"]:
        p = by_id[s["unitId"]]
        proposal = {k: s[k] for k in ("decision", "archetypeId", "baseArchetypeId",
                                      "confidence", "rationale")}
        proposal["by"] = interp["model"]
        p["archetypeProposal"] = proposal
        if s["decision"] == "reuse":
            p["archetypeId"] = s["archetypeId"]


# ─────────────────────────────────────────────────────────────────────────────
# linha de comando
# ─────────────────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None, source=None) -> int:
    ap = argparse.ArgumentParser(description="Pesquisador de localidades: país -> rascunho do gazetteer")
    ap.add_argument("country", help="código ISO 3166-1 alfa-2 do país (es, pt, ar, jp...)")
    ap.add_argument("--depth", type=int, default=2,
                    help="níveis administrativos abaixo do país (padrão 2)")
    ap.add_argument("--min-pop", type=int, default=100_000,
                    help="população mínima para uma cidade entrar (padrão 100000)")
    # Município, não Q515 ('cidade'): na Espanha, por exemplo, Bilbao ou Vigo são só
    # 'municipio de España', e o Q515 fica em itens de núcleo urbano ('Ciudad de Madrid')
    # que duplicam o município. O município é a unidade que tem a população oficial.
    ap.add_argument("--settlement", default="Q15284",
                    help="classe do Wikidata que conta como cidade (padrão Q15284, 'município')")
    ap.add_argument("--lang", help="língua dos nomes (padrão: a língua oficial do país)")
    ap.add_argument("--offline", action="store_true", help="usa só o cache, sem rede")
    ap.add_argument("--interpret", action="store_true",
                    help="sugere arquétipos com a Claude (precisa de `pip install anthropic`)")
    ap.add_argument("--grain-level", type=int,
                    help="nível do grão cultural a interpretar (padrão: o último nível administrativo)")
    ap.add_argument("--promote", action="store_true",
                    help="copia o rascunho para gazetteer/<país>.json (não sobrescreve)")
    ap.add_argument("--force", action="store_true", help="com --promote: sobrescreve o gazetteer")
    args = ap.parse_args(argv)

    cc = args.country.lower()
    if not re.fullmatch(r"[a-z]{2}", cc):
        ap.error("use o código de duas letras do país, ex.: es, pt, ar")
    out = ROOT / "research" / cc
    draft_file = out / "gazetteer.draft.json"

    if args.promote:
        if not draft_file.exists():
            print(f"sem rascunho em {draft_file}; rode antes: python3 tools/research.py {cc}",
                  file=sys.stderr)
            return 2
        target = ROOT / "gazetteer" / f"{cc}.json"
        if target.exists() and not args.force:
            print(f"{target} já existe — é pesquisa revisada, não vou sobrescrever. "
                  "Use --force se for mesmo o que você quer.", file=sys.stderr)
            return 2
        draft = json.loads(draft_file.read_text(encoding="utf-8"))
        draft["source"] = draft["source"].replace(" — RASCUNHO: revise níveis, cidades e "
                                                  "arquétipos antes de promover", "")
        target.write_text(json.dumps(draft, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"✓ {target}  ({len(draft['places'])} localidades)\n"
              f"  próximo: python3 tools/worldbuild.py --country {cc}")
        return 0

    src = source or WikidataSource(out / "cache", offline=args.offline)
    try:
        res = research_structure(src, cc, args.depth, args.min_pop, args.settlement, args.lang)
    except SourceError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    corr_file = out / "corrections.json"
    corr = json.loads(corr_file.read_text(encoding="utf-8")) if corr_file.exists() else {}
    try:
        applied = apply_corrections(res, corr)
        accepted = {}
        for a in corr.get("accept", []):
            if not (a.get("why") or "").strip():
                raise CorrectionError(f"accept de `{a.get('id')}` sem `why`")
            accepted[a["id"]] = a["why"]
    except CorrectionError as e:
        print(f"✗ {corr_file.relative_to(ROOT)}: {e}", file=sys.stderr)
        return 1
    moves = descend_single_child(res)
    anomalies = find_anomalies(res, level_names_for(res), accepted)
    res["review"] = {"applied": applied, "moves": moves, "anomalies": anomalies}
    gaz = to_gazetteer(res, date.today().isoformat(), anomalies)

    interp = None
    if args.interpret:
        grain = args.grain_level if args.grain_level is not None else max(res["admin_depth"] - 1, 0)
        interp = interpret(gaz, grain)
        apply_interpretation(gaz, interp)
        (out / "interpretation.json").write_text(json.dumps(interp, ensure_ascii=False, indent=1),
                                                 encoding="utf-8")

    out.mkdir(parents=True, exist_ok=True)
    draft_file.write_text(json.dumps(gaz, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    report = write_report(res, gaz, interp, src)
    (out / "report.md").write_text(report, encoding="utf-8")

    n_units, n_cities = len(res["units"]), len(gaz["places"]) - len(res["units"])
    print(f"✓ {gaz['country']['name']}: {n_units} divisões em {res['admin_depth']} nível(is), "
          f"{n_cities} cidades  → {draft_file.relative_to(ROOT)}")
    print(f"  níveis: {' › '.join(gaz['country']['levels'])}")
    open_ = sum(1 for a in anomalies if "accepted" not in a)
    print(f"  revisão: {len(applied)} correção(ões) aplicada(s), {len(moves)} cidade(s) movida(s), "
          f"{open_} ponto(s) em aberto")
    if interp:
        c = Counter(s["decision"] for s in interp["suggestions"])
        print(f"  arquétipos sugeridos: {c.get('reuse', 0)} reutilizados, "
              f"{c.get('variant', 0)} variantes, {c.get('new', 0)} novos")
    print(f"  relatório: {(out / 'report.md').relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
