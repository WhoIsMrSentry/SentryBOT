/* The page "Sistem": the parts inside the robot, each with a line to its place in the model. */
import { PARTS } from "./parts.js";
import { esc } from "./text.js";

export class Inside {
  constructor(list, wires) {
    this.list = list;
    this.wires = wires;
    const row = (part, i) => `<li data-i="${i}"><em>${i + 1}</em><span>${part.name}</span><b></b><small></small><i hidden></i></li>`;
    list.innerHTML = ["L", "R"]
      .map((side) => `<ul class="${side}">${PARTS.map((part, i) => (part.side === side ? row(part, i) : "")).join("")}</ul>`)
      .join("");
    this.rows = PARTS.map((_, i) => list.querySelector(`[data-i="${i}"]`));
  }

  /** What every part measures now. A part that does not answer says so in its own row. */
  fill(parts, colorOf) {
    PARTS.forEach((part, i) => {
      const now = parts[part.key];
      if (!now) return;
      const row = this.rows[i];
      row.style.setProperty("--c", colorOf(part.module));
      row.classList.toggle("off", !now.ok);
      row.querySelector("b").textContent = now.value;
      row.querySelector("small").innerHTML = esc((!now.ok && now.why) || now.detail || part.about);
      const bar = row.querySelector("i");
      bar.hidden = typeof now.share !== "number";
      if (!bar.hidden) bar.style.setProperty("--g", now.share);
    });
  }

  /** Lines from the names to the parts; on a narrow page only numbers, which the list repeats. */
  draw(podium, wide, colorOf) {
    const box = this.wires.getBoundingClientRect();
    const mark = (at, color) => `<circle cx="${at.x}" cy="${at.y}" r="4.5" fill="${color}"/>`;
    this.wires.innerHTML = PARTS.map((part, i) => {
      const at = podium.anchor(part.at, part.on);
      const color = colorOf(part.module);
      if (!wide) {
        return `<circle cx="${at.x}" cy="${at.y}" r="10" fill="#10171c" stroke="${color}"/><text x="${at.x}" y="${at.y + 4.5}">${i + 1}</text>`;
      }
      const name = this.rows[i].getBoundingClientRect();
      const left = part.side === "L";
      const x = (left ? name.right + 10 : name.left - 10) - box.left;
      const y = name.top - box.top + 14;
      const second = part.pair && podium.anchor(part.pair, part.on);
      return (
        `<path d="M${x} ${y}h${left ? 26 : -26}L${at.x} ${at.y}" stroke="${color}"/>${mark(at, color)}` +
        (second ? `<path d="M${at.x} ${at.y}L${second.x} ${second.y}" stroke="${color}"/>${mark(second, color)}` : "")
      );
    }).join("");
  }
}
