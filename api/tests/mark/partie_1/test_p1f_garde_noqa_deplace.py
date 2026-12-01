"""[.mark] Lot 10C : la garde ne prend pas un ``noqa`` déplacé pour un ``noqa`` ajouté.

Une fonction découpée emporte son ``noqa`` ailleurs dans le même fichier : le diff le montre retiré d'un endroit et ajouté
à un autre. Chaque ligne ajoutée qui porte un ``noqa`` est appariée à une ligne retirée identique (espaces de tête et de fin
enlevés), du même fichier ; chaque retirée ne sert qu'une fois. Ce qui reste sans jumelle est un vrai ajout.
"""

from api.outils import garde_de_lot as G

NOQA = "except Exception as e:  # noqa: BLE001 -- une porte ne coûte jamais l'appel"


def _diff(chemin: str, retirees: list[str], debut: int, ajoutees: list[str]) -> str:
    return (
        f"diff --git a/{chemin} b/{chemin}\n--- a/{chemin}\n+++ b/{chemin}\n"
        f"@@ -9,{len(retirees)} +{debut},{len(ajoutees)} @@\n"
        + "".join(f"-{ligne}\n" for ligne in retirees)
        + "".join(f"+{ligne}\n" for ligne in ajoutees)
    )


def _source(*lignes: str) -> str:
    return "\n".join(lignes) + "\n"


def test_un_noqa_deplace_dans_le_meme_fichier_n_est_pas_un_ajout():
    diff = _diff("api/a.py", [f"        {NOQA}"], 3, [f"    {NOQA}"])
    source = _source("x = 1", "try:", f"    {NOQA}")
    assert G.noqa_ajoutes_du_diff(diff, lambda _chemin: source) == []


def test_un_noqa_vraiment_neuf_reste_refuse():
    diff = _diff("api/a.py", [], 3, [f"    {NOQA}"])
    source = _source("x = 1", "try:", f"    {NOQA}")
    assert len(G.noqa_ajoutes_du_diff(diff, lambda _chemin: source)) == 1


def test_une_ligne_de_plus_que_de_retirees_reste_refusee():
    diff = _diff("api/a.py", [f"        {NOQA}"], 3, [f"    {NOQA}", f"    {NOQA}"])
    source = _source("x = 1", "try:", f"    {NOQA}", f"    {NOQA}")
    assert len(G.noqa_ajoutes_du_diff(diff, lambda _chemin: source)) == 1


def test_un_noqa_deplace_vers_un_autre_fichier_reste_refuse():
    diff = _diff("api/a.py", [f"    {NOQA}"], 1, []) + _diff("api/b.py", [], 3, [f"    {NOQA}"])
    source = _source("x = 1", "try:", f"    {NOQA}")
    ajoutes = G.noqa_ajoutes_du_diff(diff, lambda _chemin: source)
    assert len(ajoutes) == 1 and ajoutes[0].startswith("api/b.py:3")


LONGUE = 'x = "' + "a" * 130 + '"'  # plus de 120 caractères avant le commentaire


def test_un_noqa_ajoute_au_bout_d_une_ligne_longue_existante_est_refuse():
    diff = _diff("api/a.py", [f"    {LONGUE}"], 3, [f"    {LONGUE}  # noqa: E501"])
    source = _source("y = 1", "try:", f"    {LONGUE}  # noqa: E501")
    assert len(G.noqa_ajoutes_du_diff(diff, lambda _chemin: source)) == 1


def test_un_code_de_noqa_change_apres_le_120e_caractere_est_refuse():
    diff = _diff("api/a.py", [f"    {LONGUE}  # noqa: E501"], 3, [f"    {LONGUE}  # noqa: BLE001"])
    source = _source("y = 1", "try:", f"    {LONGUE}  # noqa: BLE001")
    assert len(G.noqa_ajoutes_du_diff(diff, lambda _chemin: source)) == 1


def test_une_ligne_longue_deplacee_a_l_identique_n_est_pas_un_ajout():
    diff = _diff("api/a.py", [f"        {LONGUE}  # noqa: E501"], 3, [f"    {LONGUE}  # noqa: E501"])
    source = _source("y = 1", "try:", f"    {LONGUE}  # noqa: E501")
    assert G.noqa_ajoutes_du_diff(diff, lambda _chemin: source) == []


def _diff_renomme(ancien: str, nouveau: str, retirees: list[str], ajoutees: list[str]) -> str:
    """Un diff ``-M`` : le fichier renommé est lu sous son nouveau nom, comme le fait git."""
    return (
        f"diff --git a/{ancien} b/{nouveau}\nsimilarity index 90%\nrename from {ancien}\nrename to {nouveau}\n--- a/{ancien}\n+++ b/{nouveau}\n"
        + "@@ -9,2 +3,2 @@\n"
        + "".join(f"-{ligne}\n" for ligne in retirees)
        + "".join(f"+{ligne}\n" for ligne in ajoutees)
    )


IMPORT = "from a.b import c  # noqa: {}"


def test_un_noqa_deplace_a_travers_un_renommage_n_est_pas_un_ajout():
    diff = _diff_renomme("api/t.py", "api/t_regles.py", [IMPORT.format("F401")], [IMPORT.format("F401")])
    source = _source("x = 1", "y = 2", IMPORT.format("F401"))
    assert G.noqa_ajoutes_du_diff(diff, lambda _chemin: source) == []


def test_un_noqa_remonte_avec_moins_de_codes_n_est_pas_un_ajout():
    """Lot 0 des trois modules : ``# noqa: E402,F401`` remonté en tête devient ``# noqa: F401`` (E402 n'a plus d'objet) ; un sous-ensemble de codes ne lève rien de neuf."""
    diff = _diff_renomme("api/t.py", "api/t_regles.py", [IMPORT.format("E402,F401")], [IMPORT.format("F401")])
    source = _source("x = 1", "y = 2", IMPORT.format("F401"))
    assert G.noqa_ajoutes_du_diff(diff, lambda _chemin: source) == []


def test_un_noqa_remonte_avec_un_code_de_plus_reste_refuse():
    diff = _diff_renomme("api/t.py", "api/t_regles.py", [IMPORT.format("F401")], [IMPORT.format("E402,F401")])
    source = _source("x = 1", "y = 2", IMPORT.format("E402,F401"))
    assert len(G.noqa_ajoutes_du_diff(diff, lambda _chemin: source)) == 1


def test_un_noqa_neuf_dans_un_fichier_renomme_reste_refuse():
    diff = _diff_renomme("api/t.py", "api/t_regles.py", [], [IMPORT.format("F401")])
    source = _source("x = 1", "y = 2", IMPORT.format("F401"))
    assert len(G.noqa_ajoutes_du_diff(diff, lambda _chemin: source)) == 1
