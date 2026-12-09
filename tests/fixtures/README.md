# Fixtures

Ces fichiers sont des **échantillons synthétiques** qui reproduisent les structures de page visées
(JSON-LD, `__NEXT_DATA__`, cartes HTML). Ils ne sont **pas** des captures des vrais sites : les sites
suisses bloquent les IP de datacenter (Akamai/Cloudflare), ce qui a empêché de les capturer à la création du projet.

Pour tester sur la vraie structure depuis votre machine :

    python -m tools.capture digitec "ps5"      # enregistre tests/fixtures/live/digitec.html et affiche le parsing

Puis ajustez le parseur si besoin et ajoutez un test sur la capture.
