"""Write a fictional Obsidian vault with known answers. Deterministic, no personal data."""
from pathlib import Path
import sys

N = {
"Projects/Lantern.md": "---\ntags: [project, active]\nowner: Mara\n---\n# Lantern\nSolar weather station for the roof. Runs on the [[Hardware/Juniper board]].\nUplink is described in [[Decisions/2026-03 radio choice]].\n",
"Projects/Lantern backlog.md": "# Lantern backlog\n- [ ] weatherproof the case\n- [ ] calibrate the rain gauge\n- [x] solder the charge controller\n",
"Projects/Harrow.md": "---\ntags: [project, paused]\nowner: Teo\n---\n# Harrow\nGarden irrigation controller. Paused until the pump is replaced, see [[Log/2026-05-14]].\n",
"Projects/Quill.md": "---\ntags: [project, active]\nowner: Ines\n---\n# Quill\nStatic site generator for the reading log. Deploy steps live in [[Runbooks/Quill deploy]].\n",
"Projects/Moth.md": "---\ntags: [project, archived]\nowner: Mara\n---\n# Moth\nOld backup script. Replaced by [[Runbooks/Backups]].\n",
"Hardware/Juniper board.md": "# Juniper board\nDev board used by [[Projects/Lantern]].\n- supply voltage: 3.3 V\n- deep sleep current: 14 uA\n- flash: 8 MB\n",
"Hardware/Sorrel board.md": "# Sorrel board\nSpare board, not used by any project.\n- supply voltage: 5 V\n- deep sleep current: 90 uA\n- flash: 4 MB\n",
"Hardware/Pump.md": "# Pump\nModel: Brook 220. Used by [[Projects/Harrow]].\nReplacement part number: BK-220-S7\n",
"Decisions/2026-03 radio choice.md": "# Radio choice\nStatus: superseded by [[Decisions/2026-06 radio revisit]].\nWe picked Wi-Fi for Lantern because it was already in the house.\n",
"Decisions/2026-06 radio revisit.md": "# Radio revisit\nStatus: accepted.\nLantern moves from Wi-Fi to LoRa at 868 MHz. Wi-Fi drained the battery overnight.\n",
"Decisions/2026-04 static hosting.md": "# Static hosting\nStatus: accepted.\nQuill is hosted on a small VPS named fennel.\n",
"Runbooks/Quill deploy.md": "# Quill deploy\n1. run the build\n2. rsync to the host in [[Decisions/2026-04 static hosting]]\n3. purge the cache on port 8143\n",
"Runbooks/Backups.md": "# Backups\nNightly at 02:40. Target is the disk labelled cedar. Keep 21 days.\n",
"Runbooks/Restore.md": "# Restore\nMount cedar read-only first. Test one file before restoring the rest.\n",
"Log/2026-05-14.md": "# 2026-05-14\nHarrow pump seized. Teo ordered the replacement listed in [[Hardware/Pump]].\n",
"Log/2026-06-02.md": "# 2026-06-02\nLantern battery flat again by morning. Mara suspects the radio.\n",
"Log/2026-06-20.md": "# 2026-06-20\nMoved backups to cedar. Retired [[Projects/Moth]].\n",
}
TOPICS = ["sourdough", "tide tables", "bike chain", "film scanning", "mushroom walk", "guitar strings", "tax folder", "seed swap",
          "darkroom", "kettle repair", "map folding", "bookbinding", "bird count", "typewriter", "wool dye", "compost"]


def main(out: Path):
    for i, t in enumerate(TOPICS):
        N[f"Misc/{t}.md"] = f"# {t.title()}\nLoose notes about {t}. Item {i + 1} on the someday list.\n" + "".join(
            f"- {t} detail {j}: check again in week {(i * 7 + j * 3) % 52}\n" for j in range(1, 13))
    for name, text in N.items():
        p = out / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    print(len(N), "notes")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
