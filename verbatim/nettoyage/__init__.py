"""Nettoyage audio non destructif : réduction du bruit (DeepFilterNet3, DPDFNet ou filtre
classique), détection des bruits ponctuels (CED, équivalent de YAMNet), repérage de la
parole (Silero VAD), atténuation douce et normalisation.

Chaque moteur est un module indépendant : s'il manque ou échoue, le reste fonctionne.
L'enregistrement original n'est jamais modifié ; le résultat est un fichier à part,
de même durée, pour garder la synchronisation avec la transcription."""
