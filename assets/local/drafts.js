"use strict";

// The tab keeps its own edits across reloads. A new tab can recover the last
// browser copy. Explicitly saving to the board still uses the card's version.
class ReviewDrafts {
  constructor() {
    this.board = "";
    this.edits = new Map();
    this.restored = new Set();
    this.storageAvailable = true;
  }

  open(board) {
    if (this.board === board) return;
    this.board = board;
    this.edits.clear();
    this.restored.clear();
  }

  key(id) {
    return "workboard:" + this.board + ":draft:" + id;
  }

  get(id) {
    if (!this.edits.has(id)) {
      let edit = null;
      for (const name of ["sessionStorage", "localStorage"]) {
        try {
          const saved = JSON.parse(window[name].getItem(this.key(id)));
          if (saved && Number.isInteger(saved.version) && typeof saved.token === "string") {
            edit = saved;
            this.restored.add(id);
            break;
          }
        } catch {
          /* Storage can be unavailable in a private browser. */
        }
      }
      this.edits.set(id, edit);
    }
    return this.edits.get(id);
  }

  has(id) {
    return Boolean(this.get(id));
  }

  set(id, edit) {
    this.restored.delete(id);
    edit.token = crypto.randomUUID();
    this.edits.set(id, edit);
    this.storageAvailable = false;
    for (const name of ["localStorage", "sessionStorage"]) {
      try {
        window[name].setItem(this.key(id), JSON.stringify(edit));
        this.storageAvailable = true;
      } catch {
        /* Keep the current edit in memory. */
      }
    }
  }

  delete(id) {
    const token = this.get(id)?.token;
    for (const name of ["sessionStorage", "localStorage"]) {
      try {
        const saved = JSON.parse(window[name].getItem(this.key(id)));
        if (saved?.token === token) window[name].removeItem(this.key(id));
      } catch {
        /* The in-memory change still applies. */
      }
    }
    this.edits.set(id, null);
    this.restored.delete(id);
  }
}
