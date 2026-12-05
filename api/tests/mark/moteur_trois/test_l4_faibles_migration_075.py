"""[.mark] Lot 4, faible de la 075 (audit 2 de L4-5 ; ``etat.md`` « Faibles du lot 4 ») : le ``RAISE NOTICE`` de la montée ne citait que les zones ; un type changé
(``delai_annonce``) n'était qu'au journal du module. Précision de Pierre (04/12 23 h) : la migration liste les restaurants à prévenir (établissement, zone ou type, avant,
après). Après : chaque type changé est aussi dit à la montée ; un type dans la règle n'est pas dit.

| Test | Ce qu'il prouve |
|---|---|
| ``test_la_075_dit_chaque_type_change`` | ``emporter`` 33 → 35 et ``livraison`` 300 → vide sont dits (établissement, type, avant, après) ; ``sur_place`` à 20 ne l'est pas |
"""

from __future__ import annotations

from pathlib import Path

from api.db.bases_clients import connexion as schema
from api.tests.mark import test_base_client as BASE
from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a

base_essai, base_prete = BASE.base_essai, BASE.base_prete
DESCENTES = Path(schema.__file__).parent / "migrations" / "descentes"
MIGRATION = 75
# décor (R-C, clôture L4-rouges-2) : la 076 (L4-6) est venue au-dessus ; les plus hautes descendent d'abord (``descendre_jusqu_a``, commun avec la 068 et la 076),
# la 075 se descend et se remonte comme avant, puis ``appliquer_migrations`` remonte la 075 et toutes les plus hautes. Une 077 ne recasse rien.
HAUTES = [m.version for m in schema.migrations() if m.version > MIGRATION]


async def test_la_075_dit_chaque_type_change(base_prete):  # noqa: F811
    descente = (DESCENTES / f"{MIGRATION:03d}-descente.sql").read_text(encoding="utf-8")
    c = await schema.connecter_proprietaire(base_prete)
    try:
        await descendre_jusqu_a(c, MIGRATION + 1)  # décor : les plus hautes d'abord
        async with c.transaction():
            await c.execute(descente)
        site = await c.fetchval(
            "WITH e AS (INSERT INTO mark.entreprise (raison_sociale) VALUES ('E') RETURNING id) "
            "INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 't75', 'Pizzeria des types', 'Europe/Paris' FROM e RETURNING id"
        )
        for type_, delai in (("emporter", 33), ("livraison", 300), ("sur_place", 20)):
            await c.execute("INSERT INTO mark.resto_reglage_type (site_id, type, delai_annonce) VALUES ($1, $2, $3)", site, type_, delai)
        notices: list[str] = []
        c.add_log_listener(lambda _c, message: notices.append(str(message)))
        assert await schema.appliquer_migrations(c) == [MIGRATION, *HAUTES]
        des_types = [n for n in notices if "Pizzeria des types" in n]
        assert any("emporter" in n and "33" in n and "35" in n for n in des_types), notices
        assert any("livraison" in n and "300" in n and "vide" in n for n in des_types), notices
        assert not any("sur_place" in n for n in des_types), notices  # dans la règle : rien à dire
        assert all(str(site) in n for n in des_types), des_types  # l'établissement, par son numéro et son nom
    finally:
        await c.close()
