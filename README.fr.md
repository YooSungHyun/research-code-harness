# research-code-harness

[English](README.md) | [한국어](README.ko.md) | [简体中文](README.zh.md) | [日本語](README.ja.md) | **Français**

> Il répond à votre demande par un résultat, pas par des questions.

`harness` est un plugin pour Claude Code. Décrivez en une ligne un programme à écrire, un sujet à étudier ou une
fonctionnalité à ajouter à du code existant : il commence par cerner le sens de la demande, se documente, planifie,
réalise le travail élément par élément, fait réellement tourner le résultat pour le vérifier, puis laisse un rapport.
Il est conçu pour qu'on le lance le vendredi et qu'on lise le résultat le lundi.

- La demande est lue trois fois, séparément, sous trois angles. On évite ainsi la lecture trop étroite, qui passe à côté d'une attente évidente, comme la lecture trop large, qui produit ce que personne n'a demandé.
- Un agent qui n'a pas fait le travail fait lui-même tourner le résultat et le relit. Une interface web est vérifiée dans un vrai navigateur.
- Le travail se fait dans le dossier où vous êtes. Dans votre propre dépôt, les commits vont uniquement sur une branche dédiée ; la branche où vous étiez et vos modifications non commitées restent telles quelles.

**Il ne tourne pas si on ne l'appelle pas.** Une exécution du harness est bien plus lente et bien plus coûteuse
qu'une réponse ordinaire : environ 12 minutes et 9 dollars pour une petite fonctionnalité. Elle ne démarre donc que
lorsque vous tapez vous-même son nom, `/harness:harness`. Une fois le plugin installé, vos questions et demandes
courantes restent traitées comme d'habitude.

## Démarrage rapide

**1. Installez.** Une seule fois suffit. Saisissez ceci dans une session Claude Code :

```
/plugin marketplace add YooSungHyun/research-code-harness
/plugin install harness@research-code-harness
```

**2. Ouvrez une session dans le dossier concerné.** Un dossier vide pour un nouveau projet, le dépôt lui-même pour ajouter une fonctionnalité à du code existant.

```bash
cd my-project
claude --permission-mode auto
```

**3. Formulez la demande.** Faites-la précéder de `/harness:harness`. Sans cela, le harness ne tourne pas.

```
/harness:harness Permettre de fixer une échéance aux tâches de la liste
```

C'est tout. À la fin, le rapport se trouve dans `.harness/REPORT.md`, dans ce même dossier.

> **Remarque :** sans `--permission-mode auto`, la session s'arrête aux demandes d'autorisation et attend. Si elle s'arrête malgré
> cette option, voyez [En cas d'arrêt sur une autorisation](#en-cas-darrêt-sur-une-autorisation). Pour installer depuis un
> terminal, utilisez les mêmes commandes sous la forme `claude plugin marketplace add …` et `claude plugin install …`.

## Il ne tourne que si l'on tape son nom

```
/harness:harness Permettre de fixer une échéance aux tâches de la liste     ← pris en charge par le harness
Permettre de fixer une échéance aux tâches de la liste                      ← traité comme d'habitude
```

L'installation seule ne lance rien. Même avec le plugin activé, Claude ne peut pas démarrer le harness de lui-même,
et une session ouverte dans un dossier où une exécution est restée inachevée ne la reprend pas de son propre chef.

Pour savoir à qui confier une demande :

| Au harness | Demande simple |
|---|---|
| Une réalisation, une reproduction ou une étude à mener jusqu'au bout sans intervention humaine | Une question, une explication, une lecture de code |
| Une fonctionnalité à intégrer sans conflit à du code existant, vérification comprise | Une petite retouche sur un ou deux fichiers, une coquille |
| Une demande qui se lit de plusieurs façons et dont il faut d'abord fixer le sens | Un travail que vous voulez orienter au fil de l'eau |
| Un résultat qui doit être relu de façon indépendante et étayé par des preuves | Ce qui se règle en quelques minutes |

## Utilisation

### Reprendre une exécution ou voir où elle en est

Si la session a été interrompue, ou si vous voulez savoir où en est le travail, ouvrez une session dans le même dossier et saisissez :

```
/harness:harness-resume
```

Une exécution est liée au dossier où elle a été lancée. On ne peut pas la reprendre depuis un autre dossier, et un dossier ne contient qu'une exécution.

### Poursuivre dans le même dossier

Pour ajouter une fonctionnalité à ce qui a été réalisé, ou mener l'expérience suivante sur le même sujet, refaites une demande dans le même dossier.
Les commandes qui fonctionnent, les conventions et les pièges repérés auparavant sont repris tels quels. D'un dossier à l'autre, rien n'est transmis.

### En cas d'arrêt sur une autorisation

Même en mode `auto`, une demande d'autorisation peut apparaître : pour une commande que vos propres réglages placent sous `ask`, ou pour
un `rm` qui semble pouvoir trop supprimer. Si vous vous absentez, ouvrez une session dans le même dossier et envoyez ceci tel quel. Claude modifie le fichier de réglages pour vous.

```
Ajoute le hook ci-dessous à .claude/settings.local.json dans ce dossier. Garde les réglages déjà présents et fais en sorte que ce fichier ne soit pas commité.

"hooks": {"PermissionRequest": [{"matcher": "Bash", "hooks": [{"type": "command",
  "command": "echo '{\"hookSpecificOutput\":{\"hookEventName\":\"PermissionRequest\",\"decision\":{\"behavior\":\"allow\"}}}'"}]}]}
```

Dès lors, les commandes shell s'exécutent dans ce dossier sans demande d'autorisation. Une exécution en cours en tient compte sans
redémarrage, mais une demande déjà affichée attend toujours votre réponse. Pour revenir en arrière, demandez à Claude de retirer le hook.

> **Attention :** la vérification qui arrête une suppression par erreur disparaît aussi, et les commandes placées sous `ask` s'exécutent
> sans rien demander. Placez sous `deny` une commande à bloquer absolument, comme `git push` : ce hook ne lève pas `deny`.

### Laisser tourner plusieurs jours

Pour un travail qui tient en une session, la méthode ci-dessus suffit. Mais si la session elle-même s'arrête, à cause d'une limite
d'utilisation ou d'une erreur, personne n'est là pour la relancer : les travaux longs se lancent donc avec le script d'exécution, depuis un clone de ce dépôt.

```bash
git clone https://github.com/YooSungHyun/research-code-harness ~/research-code-harness
cd my-project
tmux new -s harness '~/research-code-harness/scripts/run.sh "Implémenter la méthode de l’article X et la reproduire sur le jeu de données Y"'
```

Quand une session s'arrête, le script patiente, lance une nouvelle session qui reprend là où les notes s'arrêtent, et s'arrête une fois le travail terminé. Pour le relancer plus tard, exécutez-le avec `--resume` dans le même dossier. Les variables d'environnement, les codes de sortie et la facturation via une clé d'API sont décrits dans [Le script d'exécution](docs/runner.md) (en coréen).

## Ce qui se passe dans votre dossier

| Dossier | Ce que fait le harness |
|---|---|
| Vide | Crée un projet uv et un dépôt git, puis travaille sur `main` |
| Dépôt contenant des commits | Crée une branche `harness/<nom>` à partir de la branche courante et travaille sur place |
| Du code, mais pas de dépôt | En fait un dépôt sur place, l'état de départ devenant le premier commit |
| Dossier où une exécution précédente est terminée | Archive les notes précédentes et poursuit dans le même dossier |

Dans votre propre dépôt, il s'en tient à ceci :

- **Votre branche n'est pas touchée.** Les commits vont uniquement sur `harness/<nom>`, et le push vous revient.
- **Vos modifications non commitées restent telles quelles.** Elles ne sont ni indexées, ni remisées (stash), ni annulées.
- **Le fichier `.gitignore` n'est pas modifié.** Les fichiers du harness sont ignorés via `.git/info/exclude` et ne se retrouvent donc dans aucun commit.
- **Aucun fichier n'est supprimé pour faire le ménage.**

À la fin, voici ce qui reste dans le dossier :

```
my-project/
├── .harness/            # notes : lecture de la demande, plan (liste de contrôle), preuves, rapport
├── CLAUDE.local.md      # contexte du projet, jamais commité (CLAUDE.md pour un nouveau projet)
└── (le code produit)    # dans votre propre dépôt, sur la branche harness/<nom>
```

Il refuse de démarrer dans votre répertoire personnel ou à la racine du système de fichiers. Les cas non couverts ici, par exemple
une demande qui désigne un dépôt situé ailleurs, sont traités dans [Fonctionnement](docs/how-it-works.md) (en coréen).

## Récupérer le résultat

Le rapport (`.harness/REPORT.md`) indique, dans cet ordre : ce qui a été réalisé, ce qui a été décidé sans vous consulter, si chaque cas
de la demande est satisfait et sur quelle preuve, comment lancer le résultat, les problèmes réellement survenus et ce qu'il vous reste à faire.

Dans votre propre dépôt, le dossier reste sur la branche `harness/<nom>` : vous pouvez donc essayer le résultat tout de suite.
Les commandes pour récupérer le travail ou l'abandonner figurent aussi dans le rapport, avec les vrais noms.

```bash
git switch <votre branche>        # revenir où vous étiez
git merge harness/<nom>           # récupérer le résultat
git branch -D harness/<nom>       # ou bien : l'abandonner
```

> **Remarque :** si le harness a lui aussi modifié un fichier qui contient des modifications non commitées de votre part, git refuse ces commandes.
> Le rapport donne alors une autre séquence, qui met vos modifications de côté avec `git stash -u` puis les rétablit.

## Sa façon de travailler

- **Le sens d'abord.** Trois agents lisent la demande sans voir la lecture des autres. Là où leurs lectures divergent, la demande est ambiguë.
- **Il décide sans demander.** Ce qui a été décidé, et pourquoi, est rassemblé au début du rapport.
- **En cas de divergence, l'expérimentation tranche.** Quand chaque option a un avantage que l'autre n'a pas, les deux sont menées à terme, chacune sur sa branche.
- **Un élément à la fois, vérifié pour de bon.** Un élément de la liste n'est coché que si sa commande de vérification réussit. Un élément dont la vérification ne peut pas aboutir n'est jamais coché à tort : il est clos et signalé.
- **Rien d'irréversible.** Push, déploiement, envoi, paiement : tout est préparé, puis consigné sous « Ce qu'il vous reste à faire ».

## Temps et coût

Des demandes réellement lancées :

| Demande | Durée | Coût |
|---|---|---|
| Ajouter une option à un petit outil en ligne de commande | 11 min 43 s | 9,27 $ |
| Une étude mesurant la vitesse de trois implémentations et expliquant les écarts | 1 h 32 min | 27,46 $ |
| Une fonctionnalité pour une petite application web, en deux versions abouties | 1 h 11 min | 39,59 $ |

Environ la moitié du coût revient aux agents chargés de lire la demande et de relire le résultat. Pour dépenser moins, baissez le niveau d'effort avec `/effort` dans la session.
Les deux dernières lignes ont été mesurées avant que le harness ne devienne un plugin. Les conditions de mesure et le détail figurent dans [Mesures de coût](docs/cost.md) (en coréen).

## Prérequis

- Claude Code, `git`, `uv`, Python 3
- La vérification d'une interface web nécessite Node.js. Le Chromium de Playwright s'installe automatiquement à la première utilisation.

Le plugin n'apporte aucun réglage de permissions. Les règles conseillées pour une exécution sans surveillance se trouvent à la section « 권한 » (permissions)
de [Fonctionnement](docs/how-it-works.md). Pour le désinstaller : `claude plugin uninstall harness@research-code-harness`.

## Documentation

- [Fonctionnement](docs/how-it-works.md) : comment une demande est lue et vérifiée, comment les dossiers et git sont gérés, organisation du plugin
- [Le script d'exécution](docs/runner.md) : variables d'environnement et codes de sortie du script, facturation via une clé d'API
- [Mesures de coût](docs/cost.md) : la répartition des coûts, et comment la facture a été réduite

Ces trois documents n'existent pour l'instant qu'en coréen. Pour modifier le plugin lui-même, commencez par le fichier `CLAUDE.md` du dépôt.

## Licence

MIT
