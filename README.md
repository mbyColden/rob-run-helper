# ROB RUN helper

**Un overlay pour ROB RUN qui te montre quoi garder.** Ouvre un inventaire : les objets de collection, les clés et les prix s'affichent directement sur tes cases.

![Aperçu de l'overlay en jeu](docs/img/overlay.jpg)

## Ce qu'il fait

- 🟪 **Objets de collection encadrés**, avec la couleur de la caisse : orange pour 500K, violet pour 150K, vert pour 50K.
- 💲 **Prix sur chaque objet**, avec les piles comptées (`2` × $6.9K = **$14K**).
- 🔑 **Clés repérées**, avec ce qu'elles ouvrent.
- 📋 **Panneau Collections** : ce que tu as, ce qui manque, et le gain par rapport à la revente.
- ⚡ **Automatique** : le scan se lance dès qu'un inventaire est ouvert et s'efface à la fermeture.

| Objets à garder | Panneau | Clés |
|---|---|---|
| ![](docs/img/items.jpg) | ![](docs/img/panel.jpg) | ![](docs/img/key.jpg) |

## Installation

1. Télécharge le zip depuis la page **[Releases](../../releases/latest)**.
2. Dézippe-le et lance **`RobRunHelper.exe`**. Il n'y a rien d'autre à installer.
3. En jeu (mode **borderless**), ouvre un inventaire avec un objet de collection ou une clé visible, puis appuie une fois sur **F7** pour calibrer.

C'est tout. **F9** met en pause, **Ctrl+F12** quitte.

## Sécurité

- ✅ **Lit uniquement l'écran**, comme OBS. Il ne touche jamais au jeu : ni mémoire, ni fichiers, ni touches envoyées.
- ✅ **Aucune donnée envoyée** : pas de télémétrie. Sa seule activité réseau est le téléchargement des prix publics de MetaForge.
- ✅ **Pas de droits administrateur.**
- ✅ **Open source et compilé par GitHub** à partir de ce code, avec une empreinte SHA-256 et une preuve de provenance signée pour chaque version.

Windows SmartScreen peut afficher un avertissement, parce que l'exe n'est pas encore signé : clique sur *Informations complémentaires*, puis *Exécuter quand même*. Le jeu utilise Easy Anti-Cheat : l'outil n'y touche pas, mais aucun outil tiers n'est officiellement autorisé, donc à utiliser en connaissance de cause.

👉 Comment vérifier l'exe, les réglages, l'installation depuis le code source : voir le **[guide détaillé](docs/GUIDE.md)**.

## Crédits

Données : [MetaForge](https://metaforge.app/rob-run). Police : Roboto (Apache 2.0). Projet non officiel, sans lien avec les développeurs de ROB RUN ni avec MetaForge. Licence [MIT](LICENSE).
