# Source Types And Venue Support

## Direct Venue Support

Yada has built-in URL resolvers for common scholarly and ML sources:

- arXiv: native arXiv API
- bioRxiv/medRxiv: native bioRxiv API
- PMLR: embedded BibTeX on `proceedings.mlr.press`
- OpenReview: public OpenReview notes API

These run before generic DOI extraction or translation-server fallback.

## Source-Type Hints

Use conservative source-type hints when the source category is known. Supported common hints include:

- `article`
- `journal article`
- `conference paper`
- `preprint`
- `book`
- `book chapter`
- `thesis`
- `dissertation`
- `report`
- `technical report`
- `white paper`
- `dataset`
- `software`
- `documentation`
- `manual`
- `website`
- `webpage`
- `blog post`
- `standard`
- `specification`
- `patent`
- `legal case`
- `statute`
- `presentation`
- `slides`
- `video`
- `podcast`
- `audio`
- `newspaper article`
- `magazine article`
- `encyclopedia entry`
- `working paper`

Hints guide CSL/BibTeX rendering for weaker URL or supplied metadata without replacing strong DOI/arXiv metadata. Unsupported hints are ignored with a warning.

## BibTeX Mapping

Yada maps common hints intentionally:

- journal, newspaper, and magazine articles use `@article`
- conference and proceedings papers use `@inproceedings`
- weak preprint hints use `@misc`
- strong DOI/arXiv preprint metadata stays article-like
- books use `@book`
- book chapters and encyclopedia entries use `@incollection`
- master's theses use `@mastersthesis`
- other thesis/dissertation hints use `@phdthesis` when no more specific degree information is available
- reports, technical reports, white papers, standards, specifications, and working papers use `@techreport`
- datasets, software, documentation, webpages, blog posts, patents, legal materials, presentations, videos, podcasts, and audio use `@misc`

Treat `resolved_supplied`, `resolved_partial`, missing authors/year, supplied field fills, and warnings as review items before using a bibliography unattended.
