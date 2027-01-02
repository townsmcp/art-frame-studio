// @vitest-environment happy-dom
import { beforeAll, describe, expect, it, vi } from "vitest";
import type { DeliveryEntry, FrameAlbum, FrameEntry } from "../src/api/contract";
import { phaseText } from "../src/data/delivery";
import { setLanguage } from "../src/i18n";
import type { AfFrameAlbum } from "../src/views/frames/frame-album";
import "../src/views/frames/frame-album";
import { rig, type Rig } from "./frames-rig";

type Entry = FrameAlbum["entries"][number];
type Item = { id: string; label: string };
const SHOW = "artframe_studio/frame/show";

beforeAll(() => setLanguage("en"));

const can = (f: FrameEntry): boolean => f.info.capabilities.delete === "supported" && f.info.capabilities.album_list === "supported";
const entry = (n: number, extra: Partial<Entry> = {}): Entry => ({
  album_id: 1000 + n,
  image_index: 100 + n,
  angle: 0,
  on_frame: true,
  title: `Picture ${n}`,
  description: null,
  created_by_api: false,
  proxied_thumb_url: `/t${n}`,
  image_id: `img-000${n}`,
  in_trash: false,
  deletable: "yes",
  showing: false,
  showable: true,
  ...extra,
});

async function album(r: Rig, entries: Entry[], admin = true): Promise<{ frame: FrameEntry; root: ShadowRoot }> {
  const frame = r.store.state.frames.find(can) as FrameEntry;
  const el = document.createElement("af-frame-album") as AfFrameAlbum;
  Object.assign(el, { load: { status: "ready", entries, capacity: 10, mostKept: 7 }, admin, deviceId: frame.info.device_id, basePath: "/af" });
  r.host.append(el);
  await el.updateComplete;
  return { frame, root: el.shadowRoot! };
}
const menus = (root: ShadowRoot): string[][] => [...root.querySelectorAll("af-menu")].map((m) => (m as unknown as { items: Item[] }).items.map((i) => i.id));

describe("album strip: show a picture the frame already holds", () => {
  it("offers it for every picture the frame can show, not for the one on display", async () => {
    const r = await rig();
    const { root } = await album(r, [entry(1, { showing: true }), entry(2), entry(3, { showable: false }), entry(4, { in_trash: true })]);
    expect(menus(root).map((ids) => ids.includes("show"))).toEqual([false, true, false, false]);
  });

  it("asks the server and shows the job as a ticket", async () => {
    const r = await rig();
    const { frame, root } = await album(r, [entry(2)]);
    root.querySelector("af-menu")!.dispatchEvent(new CustomEvent("af-select", { detail: { id: "show" } }));
    await vi.waitFor(() => expect(r.calls.filter((c) => c.type === SHOW).map((c) => c.payload)).toEqual([{ device_id: frame.info.device_id, image_id: "img-0002" }]));
    await vi.waitFor(() => expect(r.store.state.deliveries.some((d) => d.source === "stored" && d.image_id === "img-0002")).toBe(true));
  });

  it("is open to everybody who may send, without the administrators' items", async () => {
    const r = await rig();
    const { root } = await album(r, [entry(1, { showing: true }), entry(2)], false);
    expect(menus(root)).toEqual([["open", "show"]]);
  });

  it("marks only what is showing while the cloud still names the picture before", async () => {
    const r = await rig();
    const { root } = await album(r, [entry(1, { deletable: "on_display", showing: true }), entry(2, { deletable: "on_display", showing: false })]);
    expect([...root.querySelectorAll(".cell")].map((c) => c.classList.contains("on"))).toEqual([true, false]);
  });

  it("says what happens and why it did not work", () => {
    const d = (extra: Partial<DeliveryEntry>): DeliveryEntry => ({ source: "stored", phase: "confirming", updated_at: new Date(0).toISOString(), error: null, timings: {}, ...extra }) as DeliveryEntry;
    const c = { frameName: "Hall", frameOnline: false, stats: null, nowMs: 1000, clock: () => "" };
    expect(phaseText(d({}), c)).toContain("over Bluetooth");
    expect(phaseText(d({ phase: "failed", error: "no_bluetooth" }), c)).toContain("Bluetooth did not reach Hall");
    expect(phaseText(d({ phase: "failed", error: "not_on_frame" }), c)).toContain("nothing changed on Hall");
  });
});
