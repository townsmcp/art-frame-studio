/** What a person does with one picture on a frame, as store actions (`frame/delete`, `frame/keep`). */
import type { CommandMap, DeliveryEntry } from "../api/contract";
import type { Transport } from "./transport";

type Deleted = CommandMap["artframe_studio/frame/delete"]["res"];
type Kept = CommandMap["artframe_studio/frame/keep"]["res"];

export function frameActions(api: () => Transport, queued: (delivery: DeliveryEntry) => void) {
  return {
    /** Delete one picture on the frame, named by its `album_id`, its library `image_id` or `which`; the backend verifies the backup first. */
    deleteOnFrame: (deviceId: string, target: { album_id: number } | { image_id: string } | { which: "oldest" }, keptToo = false): Promise<Deleted> =>
      api().call("artframe_studio/frame/delete", { device_id: deviceId, ...target, ...(keptToo ? { kept_too: true } : {}) }),
    /** Keep one picture on the frame, or allow its deletion again. Nothing is sent to the frame. */
    keepOnFrame: (deviceId: string, target: { album_id: number } | { image_id: string }, keep: boolean): Promise<Kept> =>
      api().call("artframe_studio/frame/keep", { device_id: deviceId, ...target, keep }),
    /** Show a picture the frame already holds. Like a send it is a job, shown as a ticket. */
    showOnFrame: async (deviceId: string, imageId: string): Promise<void> => {
      const { delivery } = await api().call("artframe_studio/frame/show", { device_id: deviceId, image_id: imageId });
      queued(delivery);
    },
  };
}
