# Media Indexer UI Design

## Page structure

`index.html` is the explorer shell. It owns the global header, tab navigation,
shared dialogs, notifications, and the player. `js/shell.js` fetches the four
tab fragments into their panel containers before initializing the application.
Tab fragments live in `tabs/` and contain markup only:

| Tab | Fragment | Main purpose |
| --- | --- | --- |
| Library | `tabs/library.html` | Browse mounts and folders, search within a folder, adjust card size and sorting, play files, and edit metadata. |
| Media Explorer | `tabs/explorer.html` | Search indexed media, filter and sort results, and view scan progress. |
| Duplicate Review | `tabs/duplicates.html` | Filter and page through duplicate groups, review candidates, and take file actions. |
| Downloads Manager | `tabs/downloads.html` | Filter, sort, and page download tasks; retry, complete, delete, or inspect live events. |

The shared admin page remains `admin.html`; it uses the common stylesheet and
its own `admin.css`.

## JavaScript ownership

- `js/shell.js`: fetches partials, reports load failures in the page, then calls
  the application initializer.
- `js/shared/app.js`: shared state and cross-tab behavior, including the media
  player, dialogs, metadata editing, notifications, search/render helpers, and
  API operations used by multiple tabs.
- `js/tabs/library.js`: library activation, sort/card-size controls, refresh,
  and first-load behavior.
- `js/tabs/explorer.js`: search-button, Enter-key, clear-search, and input focus
  behavior.
- `js/tabs/duplicates.js`: duplicate filters, sorting, refresh, initial load,
  and sentinel-based pagination.
- `js/tabs/downloads.js`: download filters, sorting, pagination, refresh, and
  delegated row actions.

Generated action controls use `data-action` attributes. Shared and tab-level
delegated click handlers resolve those actions without inline event attributes
or functions attached to `window`. Image error handling is delegated as well.
Shared behaviors stay in `js/shared/app.js` when they are used by more than one
tab (for example, duplicate actions from both search results and review).

## Styling classes

`style.css` is the common theme and component layer. `player.css` styles the
shared player. Tab-specific sheets are loaded by `index.html`:

- `css/tabs/library.css`: `.library-*`, `.breadcrumb-*`, and `.card-size-*`.
- `css/tabs/explorer.css`: `.search-*`, `.filter-*`, and `.history-*`.
- `css/tabs/duplicates.css`: `.duplicate-*`, `.duplicates-*`, `.dup-*`, and
  `.cand-*`.
- `css/tabs/downloads.css`: `.download-*` and `.downloads-*`.

Classes used across views, such as `.btn`, `.results-toolbar`, `.vscode-table`,
`.status-badge`, and `.empty-state`, stay in the common stylesheet.

## Theme details

The interface uses a dark, VS Code-inspired palette. Shared CSS custom
properties define the page background (`--bg-dark`), panels (`--panel-bg`),
borders (`--border-color`), primary text (`--text-primary`), active text
(`--text-active`), accent (`--accent-blue`), success (`--success-green`), and
danger (`--danger-red`). Tab sheets reuse these tokens and add focused accent
colors for their content: cyan/blue for scanning and playback, violet for AI
metadata, amber for duplicate review, and green/red for success and failure
states. Tables, toolbars, panels, and controls retain the shared dark surface
and border treatment so tab-specific accents do not change the overall theme.
