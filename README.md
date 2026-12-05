# Alerte wishlist Fortnite → Telegram

Quand un élément de ta wishlist Fortnite.gg arrive dans la boutique Fortnite, tu reçois un message Telegram avec son nom, son image, son prix en V-Bucks et la date de fin de vente.

Le système vérifie la boutique **chaque matin à 7h00 (heure de Paris)**, gratuitement sur GitHub Actions, même quand ton PC est éteint. S'il n'y a rien de ta wishlist en boutique, tu ne reçois aucun message.

## Comment ça marche

```
GitHub Actions (chaque jour à 7h00, heure de Paris)
   │
   ├─ 1. fortnite.gg/wishlist?id=TON_ID  → liste des IDs de ta wishlist
   ├─ 2. fortnite.gg/shop                → boutique du moment (mêmes IDs, prix, image, date de fin)
   ├─ 3. intersection des deux listes    → correspondance exacte par ID
   ├─ 4. message Telegram pour chaque nouvel élément trouvé
   └─ 5. state.json (sauvegardé dans le dépôt) → compte depuis combien de jours chaque item est en boutique
```

- **Aucune API officielle** n'existe pour les wishlists Fortnite.gg. Le script lit la page publique de ta wishlist, qui contient la liste complète des IDs.
- **Mode secours** : si Fortnite.gg bloque une requête, le script reprend la dernière copie de ta wishlist et compare avec l'API publique `fortnite-api.com` (correspondance par nom et type).
- **Rappel quotidien** : chaque matin, tous les items de ta wishlist en boutique sont annoncés, même ceux déjà signalés la veille. Le message indique « 🛒 De retour en boutique ! » le premier jour, puis « 🔁 Toujours en boutique (2ᵉ jour) », « (3ᵉ jour) », etc. Pour n'être prévenu qu'une fois par apparition, mets `ANNOUNCE_EVERY_RUN = False` au début de `check_shop.py`.
- **Alerte de panne** : si la vérification de 7h échoue, tu reçois un message d'alerte. Un second essai a lieu automatiquement une heure plus tard, et tu es prévenu quand tout est rétabli.
- **Modifier ta wishlist** : ajoute ou retire des éléments sur Fortnite.gg, comme d'habitude. Le système relit la wishlist à chaque passage, donc il n'y a rien à reconfigurer.

---

## Installation (environ 15 minutes, sur PC)

### Étape 1 : créer ton bot Telegram

1. Dans Telegram, ouvre **@BotFather** et envoie `/newbot`.
2. Donne un nom au bot, puis un identifiant qui finit par `bot` (par exemple `ethan_fn_shop_bot`).
3. BotFather te répond avec un **token** du type `123456789:AAH...`. Garde-le, c'est ton `TELEGRAM_BOT_TOKEN`.
4. Ouvre ton nouveau bot et appuie sur **Démarrer** (`/start`). Sans cette étape, le bot n'a pas le droit de t'écrire.
5. Récupère ton **chat id** : dans un navigateur, ouvre
   `https://api.telegram.org/bot<TON_TOKEN>/getUpdates`
   et repère `"chat":{"id":123456789`. Ce nombre est ton `TELEGRAM_CHAT_ID`.
   (Si la page affiche `"result":[]`, envoie « salut » à ton bot puis recharge la page.)

### Étape 2 : trouver l'ID de ta wishlist

1. Va sur [fortnite.gg](https://fortnite.gg), connecte-toi, puis ouvre **⭐ My Wishlist**.
2. Récupère l'URL de partage de ta wishlist, de la forme `https://fortnite.gg/wishlist?id=123456`. Le nombre à la fin est ton ID.
3. **Vérifie** : ouvre cette URL dans une fenêtre de navigation privée, sans être connecté. Si tes items s'affichent, c'est bon. Sinon, ta wishlist n'est pas publique.

### Étape 3 : créer le dépôt GitHub

1. Crée un compte sur [github.com](https://github.com) si tu n'en as pas.
2. Clique sur **New repository**, nomme-le par exemple `fortnite-wishlist-alert`, choisis **Public**, puis **Create repository**.
   - Public = minutes GitHub Actions illimitées et gratuites. Ton token et ton chat id restent secrets. Les journaux d'exécution, eux, sont visibles (noms des items trouvés).
   - **Private** marche aussi : le système consomme environ 20 min par jour, soit environ 600 min/mois, sous le quota gratuit de 2 000 min/mois.
3. Sur la page du dépôt, clique sur **uploading an existing file**, puis glisse **le contenu** du dossier dézippé : `check_shop.py`, `requirements.txt`, `state.json`, `README.md` et le dossier `.github`.
   - Le dossier `.github` est caché sous Windows et macOS. Si tu ne le vois pas : **Add file → Create new file**, tape `.github/workflows/check.yml` comme nom, colle le contenu du fichier, puis **Commit**.
4. Clique sur **Commit changes**.

### Étape 4 : entrer ta configuration

Dans le dépôt : **Settings → Secrets and variables → Actions**.

Onglet **Secrets** → **New repository secret** (deux fois) :

| Nom | Valeur |
|---|---|
| `TELEGRAM_BOT_TOKEN` | le token de BotFather |
| `TELEGRAM_CHAT_ID` | ton chat id |

Onglet **Variables** → **New repository variable** :

| Nom | Valeur |
|---|---|
| `FNGG_WISHLIST_ID` | l'ID de ta wishlist (par exemple `123456`) ou l'URL complète |

Puis **Settings → Actions → General → Workflow permissions** : coche **Read and write permissions** et clique sur **Save**.

### Étape 5 : lancer et vérifier

1. Onglet **Actions** du dépôt. Si GitHub le demande, clique pour activer les workflows.
2. Choisis **Fortnite wishlist alert → Run workflow**, coche **Envoyer seulement un message de test Telegram**, puis **Run workflow**.
   → Tu dois recevoir « 👋 Test réussi » sur ton iPhone.
3. Relance **Run workflow** sans cocher la case. C'est une vraie vérification : si des items de ta wishlist sont déjà en boutique, tu les reçois tout de suite.
4. Ouvre l'exécution et l'étape **Vérifier la boutique** : le journal doit afficher `wishlist : N éléments` et `boutique fortnite.gg : N articles`.

C'est terminé : le système tourne seul et t'écrit chaque matin à 7h00 si un item de ta wishlist est en boutique. Le bouton **Run workflow** reste disponible pour vérifier à n'importe quel moment.

---

## À savoir

- **Heure de l'alerte** : GitHub ne connaît que l'heure UTC et lance parfois ses tâches en retard. Le workflow démarre donc vers 6h45 et le script attend 7h00 pile. Il gère tout seul le passage heure d'été / heure d'hiver. Un retard de GitHub de plus de 15 minutes peut décaler l'alerte de quelques minutes.
- **Ce qui peut t'échapper** : la boutique change à 01h00 (heure de Paris en hiver). Un item ajouté puis retiré dans la même journée, entre deux vérifications de 7h, ne sera pas signalé. C'est rare.
- **Changer l'heure** : dans `check.yml`, remplace `--daily=07:00` par l'heure voulue et décale le `cron` en conséquence (environ 15 min avant, en UTC).
- **Mise en veille par GitHub** : GitHub désactive les tâches planifiées d'un dépôt public sans activité pendant 60 jours. Le script écrit une petite mise à jour hebdomadaire dans `state.json` pour l'éviter. Si GitHub t'envoie quand même un e-mail « workflow disabled », clique sur **Enable** dans l'onglet Actions.
- **Plusieurs wishlists** : mets plusieurs IDs séparés par des virgules dans `FNGG_WISHLIST_ID`.
- **Remettre les compteurs de jours à zéro** : remplace le contenu de `state.json` par `{}`.

## Dépannage

| Symptôme dans le journal | Cause probable |
|---|---|
| `ThisItems introuvable` | ID faux ou wishlist non publique (refais la vérification en navigation privée) |
| `HTTP 403` sur fortnite.gg | Fortnite.gg bloque temporairement GitHub. Le mode secours prend le relais si au moins un passage a déjà réussi |
| `trop tôt` ou `déjà fait aujourd'hui` | normal : ce sont les lancements de réserve du planning |
| `Telegram sendMessage: 403` | tu n'as pas appuyé sur Démarrer dans ton bot |
| `Telegram ... 401` / `400 chat not found` | token ou chat id incorrect |
| échec à l'étape « Sauvegarder l'état » | Workflow permissions pas réglées sur « Read and write » |
