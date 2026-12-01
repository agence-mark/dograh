"""[.mark] Tranche des correctifs A, T68-8 : copier la base modèle en parallèle ne casse pas (« tuple concurrently updated »).

Le compte de connexion de la base est un rôle du serveur, commun à toutes les copies : sa mise à jour (``assurer_compte_courant``) faite par deux copies à la fois
se marchait dessus et faisait échouer au hasard un test sans lien (``test_ticket_de_secours_sort_quand_la_caisse_echoue``). Le montage des copies est maintenant sous
un verrou consultatif (le montage, jamais la logique testée)."""

from __future__ import annotations

import asyncio
import uuid

import pytest

from api.tests.mark import test_base_client as _base

base_essai, base_modele = _base.base_essai, _base.base_modele


async def test_huit_copies_du_modele_en_meme_temps(base_essai, base_modele):
    if base_modele is None:
        pytest.skip("pas de base modèle (MARK_BASE_NEUVE ou pas de Postgres)")
    noms = [f"{base_essai}_{i}_{uuid.uuid4().hex[:4]}" for i in range(8)]
    try:
        resultats = await asyncio.gather(*(_base.copier_le_modele(base_modele, nom) for nom in noms), return_exceptions=True)
        assert [r for r in resultats if r is not None] == []
    finally:
        for nom in noms:
            await _base._supprimer_base_et_roles(nom)
