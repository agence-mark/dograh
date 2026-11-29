"""[.mark] Lot 10C : la porte écrite reste découpée en petites fonctions.

La mesure et le seuil sont ceux de l'outil d'inventaire (``api.outils.inventaire_rustines``), pas un second mécanisme :
une fonction de la porte écrite qui repasse au-dessus du seuil fait échouer ce test, avec sa longueur dans le message.
"""

from pathlib import Path

from api.outils import inventaire_rustines as I

SOURCE = Path(__file__).resolve().parents[3] / "services" / "workflow" / "pipecat_engine.py"

# La fonction principale puis ses six aides (fiche du lot 10C, § 2).
LA_PORTE_ET_SES_AIDES = (
    "PipecatEngine.prendre_porte_ecrite",
    "PipecatEngine._noter_la_porte_reecrite",
    "PipecatEngine._dire_la_transition",
    "PipecatEngine._preparer_l_arrivee",
    "PipecatEngine._changer_d_etape_par_la_porte",
    "PipecatEngine._arrivee_qui_rend_la_main",
    "PipecatEngine._suite_de_l_arrivee",
)


def test_la_porte_ecrite_tient_sous_le_seuil_de_l_inventaire():
    longueurs = I.fonctions_du_fichier(SOURCE.read_text(encoding="utf-8"))
    assert LA_PORTE_ET_SES_AIDES[0] in longueurs
    trop_longues = {
        nom: longueurs[nom] for nom in LA_PORTE_ET_SES_AIDES if longueurs.get(nom, 0) > I.SEUIL_DE_LONGUEUR
    }
    assert not trop_longues, f"fonctions de plus de {I.SEUIL_DE_LONGUEUR} lignes : {trop_longues}"

