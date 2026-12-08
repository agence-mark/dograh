"""[.mark] Lot 7b-C6, reprise R3 de l'audit (ordre de « C6 révisée » : la phrase du modèle, puis la phrase réglée du code, la question toujours la dernière) : la phrase réglée posée par
la porte (la question DC10, le total…) tient jusqu'à ce qu'elle soit dite. Une décision qui fait repasser le modèle sans la dire la remet ; une fiche vide rappelée ensuite ne la perd pas.

Avant : Client « Léa, au zéro six… » + un code de remise refusé / le modèle rappelle une fiche vide / modèle « Ce code n'est pas ouvert maintenant, désolé. » seul ; la relecture du
numéro et sa question jamais dites, alors que DC10 reste ouverte et qu'un « oui » l'accepte. Après : + code « Je note le zéro six…, c'est bon ? ».
Reprise S1 du second audit : la phrase réglée d'un passage précédent ne tient que tant qu'elle est vraie. Avant : Client « Non merci, c'est tout. » (relecture à dix euros
quatre-vingt-dix) puis, dans le même tour, une regina ajoutée (une margherita, déjà prise au tour d'avant, serait refusée : PE-1) / modèle « Voilà, une margherita et une regina alors. » + code « Cela fait dix euros quatre-vingt-dix, c'est bon pour vous ? »
(total faux, question sans objet). Après : modèle « Voilà, une margherita et une regina alors. » puis la nouvelle relecture avec son total.
Vraie source, vraie porte, vraie parole et ``RepliqueVerifiee`` (les relances rendent les phrases données), sans modèle.
"""

from __future__ import annotations

from types import SimpleNamespace

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import parole as PAROLE
from api.services.mots_dits import montant_en_lettres
from api.services.pipecat.reponse_avalee import RepliqueVerifiee
from api.services.workflow import parole_de_la_fiche as PF

from .aides_de_la_commande import a_emporter, jusqu_au_numero, premier_article, question_posee
from api.tests.mark.partie_1.aides_de_la_commande import casa_sans_dessert  # décor, L4-7

# Une fiche qui ajoute et qui est identique à celle du tour d'avant est refusée, voulu (decisions-du-coordinateur.md:112, Pierre 26/11 ~17 h ; bilan-point-d-etape-7b-c.md, Q1/Q2 c corrigé) :
# ces scénarios ajoutent donc un article DIFFÉRENT (une regina) de celui du premier tour (une margherita), pour que la fiche ajoute vraiment.
REGINA = {"article": "regina", "quantite": 1, "variante": "Normale"}
PHRASE_DU_MODELE = "Voilà, une margherita et une regina alors."
REGLEE = "Pardon, je n'ai pas bien saisi. Vous pouvez répéter ?"


def _morceau(texte):
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=texte, tool_calls=None), finish_reason=None)], usage=None)


def _reprise(texte: str):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=texte, tool_calls=None), finish_reason="stop")], usage=None)


async def _voix(e, retour, phrase: str, reponses: list[str]) -> str:
    """Ce qui part à la voix : la phrase de la fiche dite seule ; sinon le modèle repasse et répond ``reponses[0]``, puis chaque relance rend la suivante (la dernière ensuite)."""
    d = PF.decider_apres_la_fiche(e.fiche_de_l_appel, retour, {"a_dire": phrase})
    if d.mode == PAROLE.A_DIRE_SEUL:
        return str(d.a_dire)
    verificateur = PF.VerificateurDeLaFiche(SimpleNamespace(_gathered_context=e.fiche_de_l_appel))
    vues: list[str] = []

    async def flux():
        yield _morceau(reponses[0])

    async def relancer(_retenue):
        vues.append("relance")
        return _reprise(reponses[min(len(vues), len(reponses) - 1)])

    verifie = RepliqueVerifiee(flux(), verificateur.controler, relancer, None, verificateur.controler_la_relance,
                               lambda *a, **k: verificateur.controler_le_silence(None, **k), lambda: REGLEE)
    return "".join(m.choices[0].delta.content or "" for m in [m async for m in verifie])


async def test_s1_un_article_ajoute_dans_le_tour_l_ancien_total_n_est_pas_dit(essai_de):
    """La relecture naît (son total suit la phrase du modèle) ; dans le même tour, une fiche ajoute une regina : l'ancien total et sa question ne sont pas dits."""
    e = await essai_de(carte=casa_sans_dessert())  # décor, L4-7 (F13 fin, C3) : la fin sans dessert, la relecture suit
    await a_emporter(e)
    await premier_article(e)
    q = question_posee(e)
    r = await e.tour("non merci, c'est tout", c_est_tout=True, **({"reponse": {"question_id": q["id"], "sens": "refuse"}} if q.get("type") == "proposition" else {}))
    assert question_posee(e).get("type") == "relecture", r
    ancien = montant_en_lettres(e.p["relecture"]["total"])
    assert PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": "Alors une margherita, ça fait douze euros."}).mode == PAROLE.SECOND_PASSAGE
    r2 = await e.fiche(ajouter=[REGINA])
    phrase = "Voilà, une margherita et une regina alors."
    dit = await _voix(e, r2, phrase, [phrase])
    assert ancien not in dit, dit
    assert dit == phrase and question_posee(e) == {}, (dit, question_posee(e))  # la relecture est tombée avec l'ajout : rien de réglé ne suit la phrase du modèle


async def test_c7_b_article_ajoute_dans_le_tour_puis_c_est_tout_la_nouvelle_relecture_dit_son_total(essai_de):
    """C7 (b), suite de S1 de bout en bout. Client « Non merci, c'est tout. » puis, dans le même tour, une regina ajoutée : rien de réglé ne suit la phrase du modèle. Tour
    suivant, Client « C'est tout. » / voulu : la relecture reposée, puis le code « Cela fait <nouveau total>, c'est bon pour vous ? » ; jamais l'ancien total ; la phrase du
    total est notée dite au jeton de la NOUVELLE relecture (un « oui » vaut accord pour elle seule)."""
    e = await essai_de(carte=casa_sans_dessert())  # décor, L4-7 (F13 fin, C3) : la fin sans dessert, la relecture suit
    await a_emporter(e)
    await premier_article(e)
    q = question_posee(e)
    r = await e.tour("non merci, c'est tout", c_est_tout=True, **({"reponse": {"question_id": q["id"], "sens": "refuse"}} if q.get("type") == "proposition" else {}))
    ancien, jeton_ancien = montant_en_lettres(e.p["relecture"]["total"]), e.p["relecture"]["jeton"]
    PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": "Alors une margherita."})
    r2 = await e.fiche(ajouter=[REGINA])
    assert await _voix(e, r2, PHRASE_DU_MODELE, [PHRASE_DU_MODELE]) == PHRASE_DU_MODELE
    r3 = await e.tour("c'est tout", c_est_tout=True)
    assert question_posee(e).get("type") == "relecture" and e.p["relecture"]["jeton"] != jeton_ancien, (r3, question_posee(e))
    nouveau = montant_en_lettres(e.p["relecture"]["total"])
    assert nouveau != ancien
    phrase = f"Alors une margherita et une regina à emporter, ça fait {nouveau}, c'est bon pour vous ?"  # Gemma dit le total, le code ne dit rien
    dit = await _voix(e, r3, phrase, [phrase])
    assert dit == phrase and ancien not in dit, dit
    assert PAROLE.total_dit(e.p, e.p["relecture"]["jeton"]) and not PAROLE.total_dit(e.p, jeton_ancien), dit


MARGHERITA = {"article": "margherita", "quantite": 1, "variante": "Normale"}
QUESTION_DU_MODELE = "Une deuxième margherita, ou c'était la même ?"


async def _relecture_puis_la_meme_margherita_redite(essai_de):
    """Le scénario d'origine de S1 : la relecture naît (« Non merci, c'est tout. »), puis, dans le même tour, la fiche redit la margherita du premier tour. Rend l'essai, le retour de la fiche refusée et l'ancien total en lettres."""
    e = await essai_de(carte=casa_sans_dessert())  # décor, L4-7 (F13 fin, C3) : la fin sans dessert, la relecture suit
    e.voix = False  # rien n'est dit tant que ``_voix`` ne le dit pas : le total de la relecture n'est noté dit que s'il part vraiment à la voix
    await a_emporter(e)
    await premier_article(e)
    q = question_posee(e)
    r = await e.tour("non merci, c'est tout", c_est_tout=True, **({"reponse": {"question_id": q["id"], "sens": "refuse"}} if q.get("type") == "proposition" else {}))
    assert question_posee(e).get("type") == "relecture", r
    ancien = montant_en_lettres(e.p["relecture"]["total"])
    assert PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": "Alors une margherita, ça fait douze euros."}).mode == PAROLE.SECOND_PASSAGE
    return e, await e.fiche(ajouter=[MARGHERITA]), ancien


async def _la_question_du_modele_apres_le_refus(e, r2) -> str:
    """La fiche est refusée ; le modèle repasse, rappelle une fiche vide (rien n'est dû) avec sa question : ce qui part à la voix (Q3 du point d'étape)."""
    assert PF.decider_apres_la_fiche(e.fiche_de_l_appel, r2, {"a_dire": "Voilà, deux margherita alors."}).mode == PAROLE.SECOND_PASSAGE
    return await _voix(e, await e.fiche(), QUESTION_DU_MODELE, [QUESTION_DU_MODELE])


async def test_s1_la_meme_margherita_redite_refusee_la_question_du_modele_finit_la_replique_sans_l_ancien_total(essai_de):
    """Le scénario d'origine de S1, margherita redite (consigne de Pierre du 27/11 ; decisions-du-coordinateur.md:112, Pierre 26/11 ~17 h, Q1/Q2 c corrigé) : la fiche est refusée
    (``fiche_identique_au_tour_d_avant``), le modèle demande « une de plus ou la même ? ». Avant PE-1 : « Une deuxième margherita, ou c'était la même ? Cela fait dix euros quatre-vingt-dix,
    c'est bon pour vous ? » (deux questions, l'ancien total, un « oui » ambigu). Après : la question du modèle seule finit la réplique ; la relecture reste en attente, son total attend le tour suivant."""
    e, r2, ancien = await _relecture_puis_la_meme_margherita_redite(essai_de)
    assert "fiche_identique_au_tour_d_avant" in str(r2), r2
    jeton = e.p["relecture"]["jeton"]
    dit = await _la_question_du_modele_apres_le_refus(e, r2)
    assert dit == QUESTION_DU_MODELE, dit
    assert ancien not in dit and "c'est bon pour vous" not in dit, dit
    assert question_posee(e).get("type") == "relecture" and e.p["relecture"]["jeton"] == jeton, question_posee(e)
    assert not PAROLE.total_dit(e.p, jeton), "le total n'a pas été dit : un « oui » ne vaut pas accord"


async def test_s1_la_meme_margherita_redite_puis_c_etait_la_meme_le_total_est_dit_au_tour_suivant(essai_de):
    """Suite du précédent : le client répond « c'était la même, c'est tout ». Le tour suivant dit la phrase réglée du total de la relecture restée en attente (jamais dite : elle n'est pas « déjà dite »), avec sa question, et la note dite à son jeton."""
    e, r2, ancien = await _relecture_puis_la_meme_margherita_redite(essai_de)
    assert await _la_question_du_modele_apres_le_refus(e, r2) == QUESTION_DU_MODELE
    r3 = await e.tour("c'était la même, c'est tout", c_est_tout=True)
    phrase = f"D'accord, une seule margherita alors, ça fait {ancien}, c'est bon pour vous ?"  # Gemma dit le total de la relecture restée en attente
    dit = await _voix(e, r3, phrase, [phrase])
    assert dit == phrase, dit
    assert question_posee(e).get("type") == "relecture" and PAROLE.total_dit(e.p, e.p["relecture"]["jeton"]), dit


async def test_s1_la_meme_margherita_redite_puis_c_etait_la_meme_seul_le_total_est_redit_tout_de_suite(essai_de):
    """Décision d'Evan du 25/11 9 h 30 (« la phrase du total porte la question de l'accord ; le modèle relit sans poser la question ; le oui ne vaut qu'une fois le total entendu ») et
    coordinateur 27/11 (R8) : Client « C'était la même. » seul (fiche vide) après « une deuxième, ou la même ? » / voulu : la phrase du modèle, puis le code redit tout de suite la relecture
    restée en attente avec son total réglé, sa question à la fin ; le total est noté dit au jeton de la relecture. Jamais un « oui » écarté faute de total entendu."""
    e, r2, ancien = await _relecture_puis_la_meme_margherita_redite(essai_de)
    assert await _la_question_du_modele_apres_le_refus(e, r2) == QUESTION_DU_MODELE
    jeton = e.p["relecture"]["jeton"]
    assert not PAROLE.total_dit(e.p, jeton)
    r3 = await e.tour("c'était la même")
    phrase = f"D'accord, une seule margherita alors, ça fait {ancien}, c'est bon pour vous ?"
    dit = await _voix(e, r3, phrase, [phrase])
    # Gemma dit tout : le total, une seule question à la fin ; le code ne l'ajoute plus
    assert dit == phrase and dit.count("?") == 1, dit
    assert question_posee(e).get("type") == "relecture" and PAROLE.total_dit(e.p, e.p["relecture"]["jeton"]), dit


async def test_s1_c_est_tout_puis_une_seconde_fiche_qui_appelle_la_fin_un_seul_total_dit_et_le_oui_vaut_accord(essai_de):
    """R8 : Client « Non merci, c'est tout. » (la relecture naît, sa phrase réglée attend la phrase du modèle) puis, dans le même tour, une seconde fiche qui appelle la fin (rien n'a changé).
    Rien n'est noté dit tant que la voix ne le dit pas (``voix = False``) / voulu : UN seul total dit, noté au jeton de la relecture qui attend ; le « oui » du tour suivant vaut accord."""
    e = await essai_de(carte=casa_sans_dessert())  # décor, L4-7 (F13 fin, C3) : la fin sans dessert, la relecture suit
    e.voix = False
    await a_emporter(e)
    await premier_article(e)
    q = question_posee(e)
    r = await e.tour("non merci, c'est tout", c_est_tout=True, **({"reponse": {"question_id": q["id"], "sens": "refuse"}} if q.get("type") == "proposition" else {}))
    assert question_posee(e).get("type") == "relecture", r
    total = montant_en_lettres(e.p["relecture"]["total"])
    assert PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": "Alors une margherita."}).mode == PAROLE.SECOND_PASSAGE
    r2 = await e.fiche(c_est_tout=True)
    phrase = f"Alors une margherita à emporter, ça fait {total}, c'est bon pour vous ?"
    dit = await _voix(e, r2, phrase, [phrase])
    assert dit == phrase and dit.count(total) == 1, dit
    jeton = e.p["relecture"]["jeton"]
    assert question_posee(e).get("type") == "relecture" and PAROLE.total_dit(e.p, jeton), dit
    r3 = await e.tour("oui", reponse={"question_id": question_posee(e)["id"], "sens": "accepte"})
    assert (r3.get("faits") or {}).get("recapitulatif") != "pas_entendue" and "pas_entendue" not in str(r3), r3

