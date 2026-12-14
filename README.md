# IntemporelAudioScrib

Logiciel Windows de transcription d'entretiens, entièrement sur l'ordinateur : l'audio n'est jamais envoyé sur Internet.

- **Transcription** automatique (français et autres langues) avec horodatage.
- **Séparation des intervenants** : automatique, ou en indiquant le nombre de personnes ; renommer, regrouper deux voix, changer l'intervenant d'une réplique.
- **Éditeur** : clic sur l'heure d'une réplique pour l'écouter, correction directe du texte, couper / fusionner des répliques, rechercher et remplacer, enregistrement automatique.
- **Exports** : Word (.docx), texte (.txt), sous-titres SRT et WebVTT (2 lignes de 42 caractères maximum, 7 s maximum, jamais deux intervenants dans le même sous-titre).

## Installer

Télécharger `IntemporelAudioScrib-Installation-….exe` dans l'onglet **Releases** du dépôt (« IntemporelAudioScrib — dernière version ») et le lancer. L'installation ne demande pas de droits administrateur. Au premier usage, les modèles d'IA sont téléchargés (environ 1,7 Go pour la qualité « Précise »), puis tout fonctionne hors ligne.

Windows peut afficher « Windows a protégé votre ordinateur » car l'installateur n'est pas signé : cliquer sur « Informations complémentaires » puis « Exécuter quand même ».

## Raccourcis

| Touche | Action |
|---|---|
| Échap ou Ctrl+Espace | Lecture / pause (reprend 1 s avant) |
| F1 / F2 | Reculer / avancer de 3 s |
| Ctrl+Entrée | Couper la réplique au curseur |
| Ctrl+Maj+Entrée | Fusionner avec la réplique suivante |
| Ctrl+H | Rechercher et remplacer |
| Ctrl+I | Renommer ou regrouper les intervenants |

## Développement

```
pip install -r requirements.txt
python -m verbatim                      # ouvre le logiciel
python -m pytest tests                  # tests de la logique
```

Chaque envoi sur GitHub lance sur une machine Windows : les tests, deux transcriptions d'un entretien de synthèse à deux voix (vérification de la séparation des intervenants), l'essai de l'interface avec captures d'écran, la construction du logiciel et de l'installateur, puis une installation silencieuse. Les résultats sont publiés dans la branche `resultats-tests`.

## Briques libres utilisées

Code de IntemporelAudioScrib : écrit pour ce projet. Bibliothèques et modèles : Whisper (OpenAI, MIT) via faster-whisper et CTranslate2 (MIT) ; sherpa-onnx (Apache 2.0) avec la segmentation pyannote 3.0 (MIT) et l'empreinte vocale NVIDIA NeMo TitaNet small (CC BY 4.0) ; Qt for Python / PySide6 (LGPL v3, bibliothèques non modifiées et remplaçables) ; python-docx (MIT) ; Silero VAD (MIT) inclus dans faster-whisper.
