# sedimo (français)

**Une mémoire pour agents IA où les entrées se déposent dans des fiches, par lots. Un seul rédacteur, du Markdown, rien de perdu.**

> Nom provisoire. État : débuts (0.1). Utilisé en production par Moris, l'assistant personnel qui fait aussi tourner
> [IndexTrail](https://indextrail.pages.dev). sedimo est la version générique, réécrite, de la mémoire de Moris,
> sans aucune donnée personnelle.

Un agent tient mal sa propre mémoire : il écrase des faits, les recopie sur plusieurs pages, garde ce qui est
périmé et relit tout à chaque fois. sedimo lui retire le stylo :

1. **Le Tampon.** L'agent écrit une entrée courte à la fois (un fait, une décision, une personne, une leçon de
   recette), toujours avec sa source. C'est son seul droit d'écriture. L'entrée est cherchable dès qu'elle est écrite.
2. **Le rangement par lot.** Plus tard, un seul rédacteur vide le Tampon. Il choisit la destination de chaque entrée
   d'après le *début* de chaque fiche (jamais toute la mémoire), puis réécrit une fois chaque fiche touchée, avec ses
   seules entrées. Un petit modèle suffit pour la première étape.
3. **Des fiches à état en tête.** Une fiche de sujet commence par où on en est (State), puis les faits datés, les
   décisions et le reste à faire, chacun avec `[src: …]`. Un fait qui ne vaut plus est clos (`→ end 2027-02-02`),
   jamais effacé. Le bas de la fiche est un journal qui ne fait que s'allonger : on le cherche, on ne le charge pas.
4. **Un contrôle sans modèle.** Avant d'écrire une fiche, du code simple vérifie qu'aucune ligne datée n'a été perdue
   ni changée, que le titre et les sections sont intacts et qu'aucun secret n'est entré. En cas d'échec, la fiche
   n'est pas touchée et les entrées attendent au Tampon.
5. **Les recettes.** La façon de faire vit à part de ce qui s'est passé : une procédure courte par action, sans date
   ni nom, avec une ligne « Done when ». Les leçons des travaux finis y sont fondues.
6. **La recherche par les mots et par le sens.** SQLite FTS5 (BM25) et vecteurs, fusionnés par rang (RRF). Un
   résultat donne un chemin ; l'agent charge ensuite cette seule fiche.
7. **Le ménage de nuit.** Seules les fiches modifiées dans la journée sont relues : doublons et faits périmés clos,
   lignes fausses corrigées contre leur source. Il déplace et il clôt, il ne résume jamais. Un commit git par passe.

Le détail des dossiers, l'exemple de fiche et les commandes sont dans le [README anglais](README.md). Pour essayer :

```sh
git clone https://github.com/Sam-mtd/sedimo && cd sedimo
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[test]" && python -m pytest -q
sedimo init demo --example
sedimo --memory demo search "when do we hand back the old flat"
```

L'exemple est en anglais et entièrement inventé (Noor et Tobias n'existent pas).

## Ce qui le distingue

Comparaison courte, d'après la documentation de chaque projet ; sedimo n'a pas été mesuré sur LongMemEval ni LoCoMo.

- **Letta (ex MemGPT)** : l'agent modifie lui-même ses blocs de mémoire en contexte, sur un serveur avec base de
  données. sedimo fait l'inverse : l'agent ne touche jamais une fiche, un rédacteur par lot le fait derrière un
  contrôle sans modèle. Moins immédiat, beaucoup moins de façons d'abîmer la mémoire.
- **Mem0** : un modèle extrait les faits de chaque message et décide d'ajouter, modifier ou supprimer dans une base
  de vecteurs. sedimo travaille par lot, ne supprime jamais (il clôt avec une date de fin), garde la source de chaque
  fait et stocke du Markdown lisible, suivi par git.
- **Zep / Graphiti** : un graphe de connaissances daté, dont les faits sont invalidés par date plutôt qu'effacés.
  C'est l'idée la plus proche du « → end » de sedimo, mais avec une base graphe ; sedimo garde la validité dans des
  fichiers texte.
- **Hindsight (Vectorize)** : retenir, rappeler, réfléchir, avec plusieurs sortes de mémoire et plusieurs voies de
  recherche combinées ; de bons scores annoncés par ses auteurs. C'est un service avec Postgres ; sedimo est une
  bibliothèque et un dossier, bien plus petit, et non mesuré.
- **Anthropic, « The components of agent memory »** (novembre 2026) : journaux bruts, notes, une page par sujet, un
  petit encart toujours chargé, et une consolidation hors conversation. Leur constat qu'un seul rédacteur par page
  garde mieux les faits que plusieurs agents est le pari central ici. sedimo en est une mise en œuvre : journal =
  journaux bruts, Tampon = notes, sujets = pages, ménage de nuit = consolidation. À la différence du memory tool
  d'Anthropic, où le modèle écrit lui-même ses fichiers, l'agent de sedimo n'ajoute qu'au Tampon.

## Limites

- Débuts : la méthode vient de quelques semaines d'usage quotidien dans un assistant ; ce paquet générique est neuf.
- Sans modèle, l'état (State) n'est pas réécrit et les recettes ne sont pas fondues.
- Une mémoire, une machine : un verrou de fichier, pas de serveur.
- L'encodeur par défaut (trigrammes hachés) tolère fautes et accents mais ne comprend pas le sens : pour une vraie
  recherche par le sens, installer `.[meaning]` (modèle local, par exemple `multilingual-e5-small` ou `bge-m3`).

## Licence

[Apache-2.0](LICENSE) : une bibliothèque faite pour vivre dans les agents des autres, libres ou fermés ; une licence
permissive avec clause de brevets facilite cela.
