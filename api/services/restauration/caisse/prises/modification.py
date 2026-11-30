"""[.mark] Tranche 10B-c (X9 ; audit de Pierre, point 9) : la tête d'une commande qui en remplace une déjà partie, écrite UNE fois pour toutes les caisses.

La note HubRise et le ticket de l'imprimante ouvrent sur la même tête : la marque réglée, le mot du remplacement réglé (« remplace »), le numéro court remplacé, puis
ce qui change d'une version à l'autre. Tous les mots viennent des réglages du module (``commande["modification"]``, posée par ``restauration_commande._modification``) :
aucun texte vers la cuisine n'est écrit ici.
"""

from __future__ import annotations

from typing import Any


def _noms_des_choix(choix: list[dict] | None) -> list[str]:
    """Les choix d'une ligne par leur nom, sous-choix compris (les étapes d'une formule aussi) ; un retrait à prix n'en est pas un (il est un retrait)."""
    return [n for c in choix or [] if not c.get("retire") for n in (str(c.get("nom") or c.get("option_code")), *_noms_des_choix(c.get("choix")))]


def _details_de_la_ligne(ligne: dict, mot_du_retrait: str) -> str:
    """Ce qu'une ligne porte en plus de son article : ses choix, puis ses retraits précédés du mot réglé (« <mot> a, b »)."""
    retires = sorted({*(ligne.get("retires") or []), *(str(c.get("nom")) for c in ligne.get("choix") or [] if c.get("retire"))})
    return ", ".join([*_noms_des_choix(ligne.get("choix")), *([f"{mot_du_retrait} {', '.join(retires)}"] if retires else [])])


def difference_des_lignes(avant: list[dict], apres: list[dict], textes: dict) -> str:
    """10B-c (X9 ; audit B3) : ce qui change d'une version à l'autre, par code de caisse, choix et retraits (« + 1 <nom>, - 1 <nom> (<détails>) ») ; une ligne dont
    seuls les choix ou les retraits changent s'écrit « <nom> : <ses détails> » ; le texte réglé ``aucun_article_change`` de ``textes`` (la modification, audit M4)
    quand seules d'autres données changent (prénom, heure, note)."""
    quantites: dict[tuple[str, str], int] = {}
    noms: dict[str, str] = {}
    for signe, lignes in ((-1, avant), (1, apres)):
        for ligne in lignes:
            cle = (str(ligne.get("code_caisse")), _details_de_la_ligne(ligne, textes["mot_du_retrait"]))
            quantites[cle] = quantites.get(cle, 0) + signe * int(ligne.get("quantite") or 1)
            noms.setdefault(cle[0], str(ligne.get("nom") or cle[0]))
    changees = {cle: n for cle, n in quantites.items() if n}
    morceaux: list[str] = []
    for code in dict.fromkeys(c for c, _ in changees):
        moins = [(d, n) for (c, d), n in changees.items() if c == code and n < 0]
        plus = [(d, n) for (c, d), n in changees.items() if c == code and n > 0]
        if len(moins) == len(plus) == 1 and moins[0][1] == -plus[0][1] and plus[0][0]:
            n = plus[0][1]
            morceaux.append(f"{'' if n == 1 else f'{n} '}{noms[code]} : {plus[0][0]}")
        else:
            morceaux += [f"{'+' if n > 0 else '-'} {abs(n)} {noms[code]}" + (f" ({d})" if d else "") for d, n in [*moins, *plus]]
    return ", ".join(morceaux) or textes["aucun_article_change"]


def tete_de_la_modification(commande: dict[str, Any]) -> str | None:
    """« <marque> : <mot du remplacement> <numéro court remplacé> : <différence> » ; ``None`` quand la commande ne remplace pas une commande déjà partie."""
    modification = commande.get("modification")
    if not modification:
        return None
    difference = difference_des_lignes(modification.get("lignes_avant") or [], commande.get("lignes") or [], modification)
    return f"{modification['marque']} : {modification['mot_du_remplacement']} {modification['remplace']} : {difference}"
