/** The pictures on a frame and what a person does with one (`frame/album`, `frame/delete`, `frame/keep`), split from contract.ts. */
import type { AlbumEntry, DeliveryEntry } from "./contract";

export interface FrameAlbum {
  /** `image_id`: library copy (null while not copied); `in_trash`: that copy is trashed; `pending`: gone at the frame's next wake; `kept`: never makes room; `showing`: on display by the best account there is; `showable`: the frame can be told over Bluetooth to show it; `deletable`: "on_display" never goes, `on_frame` only says that the frame has fetched it. Older backends omit new fields. */
  entries: (AlbumEntry & {
    proxied_thumb_url: string;
    image_id?: string | null;
    in_trash?: boolean;
    pending?: boolean;
    kept?: boolean;
    showing?: boolean;
    showable?: boolean;
    deletable?: "yes" | "on_display";
  })[];
  capacity: number;
  unknown_stored?: number;
  /** How many pictures can be kept on this frame. */
  most_kept?: number;
}

export interface FrameCommands {
  /**
   * Panel extension: delete one picture on the frame after its verified backup (admin), named by exactly one key.
   * A kept picture is refused (`picture_kept`) unless `kept_too` says that the person was asked.
   */
  "artframe_studio/frame/delete": {
    req: { device_id: string; kept_too?: boolean } & ({ album_id: number } | { image_id: string } | { which: "oldest" | "newest" | "random" });
    res: { deleted_index: number | null; remaining: number | null; state?: "done" | "pending" };
  };
  /** Keep one picture on the frame, so it never makes room, or allow its deletion again (admin). Refused (`keep_limit`) above `most_kept`. */
  "artframe_studio/frame/keep": {
    req: { device_id: string; keep: boolean } & ({ album_id: number } | { image_id: string });
    res: { kept: number; most_kept: number };
  };
  /** Show a picture the frame already holds, without sending it again (first generation, in Bluetooth reach). */
  "artframe_studio/frame/show": { req: { device_id: string; image_id: string }; res: { delivery: DeliveryEntry } };
}

export const FRAME_COMMANDS = ["artframe_studio/frame/delete", "artframe_studio/frame/keep", "artframe_studio/frame/show"] as const;
