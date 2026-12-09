"""[.mark] Clôture d'une seule voix (09/12) : deux défauts du souffle vus en assemblant un vrai tour.

C2 : « Ah et rajoutez-moi une calzone » gardait la formule devant le plat (recherche ambiguë, souffle muet).
C3 : la ligne d'allergie disait « fruits a coque » (le code, sans accent) au lieu du nom de l'allergène.
"""

from api.services.commande.lecture import decouper, sans_enrobage
from api.services.restauration.carte_et_allergenes.signalements import nom_de_l_allergene


def test_c2_la_formule_rajoutez_moi_est_retiree():
    assert [(m.quantite, m.texte) for m in decouper("Ah et rajoutez-moi une calzone")] == [(1, "calzone")]
    assert sans_enrobage("rajoutez-moi la calzone") == "calzone"


def test_c3_l_allergene_se_dit_par_son_nom_avec_ses_accents():
    assert nom_de_l_allergene("fruits_a_coque") == "fruits à coque"
    assert nom_de_l_allergene("crustaces") == "crustacés"
    assert nom_de_l_allergene("oeufs") == "œufs"
    assert nom_de_l_allergene("gluten") == "gluten"
