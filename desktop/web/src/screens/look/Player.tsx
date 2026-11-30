// The preview modal: a Lemo-Opuscar demo film (downloaded on first play), a YouTube video inline,
// or an uploaded reference video.

import { useEffect, useRef, useState } from "react";
import { api, errorText, urls } from "../../api/client";
import type { Library } from "../../api/types";
import { Button, Frame, Modal, Progress, bytes } from "../../ui";
import { familyOf, nameOf } from "./items";
import type { Item } from "./items";

export function Player({ item, lib, onLib, onClose, onUse }: {
  item: Item; lib: Library | null; onLib: (l: Library) => void; onClose: () => void; onUse?: () => void;
}) {
  const actions = (
    <>
      <Button variant="ghost" onClick={onClose}>Close</Button>
      {onUse && <Button variant="primary" icon="check" onClick={onUse}>Use this look</Button>}
    </>
  );
  return (
    <Modal wide title={nameOf(item)} onClose={onClose} actions={actions}>
      <div className="look-player">
        <div className="look-player-src">{familyOf(item)}</div>
        {item.tab === "lemo" ? <LemoFilm item={item} lib={lib} onLib={onLib} />
          : item.tab === "youtube" ? <YouTube videoId={item.v.video_id} title={item.v.title} />
          : item.tab === "references" && item.v.kind === "youtube" && item.v.video_id ? <YouTube videoId={item.v.video_id} title={item.v.name} />
          : item.tab === "references" ? <Video src={urls.referenceVideo(item.v.id)} />
          : null}
      </div>
    </Modal>
  );
}

function YouTube({ videoId, title }: { videoId: string; title: string }) {
  return (
    <Frame className="look-player-frame">
      <iframe
        src={`${urls.youtubeEmbed(videoId)}&autoplay=1`}
        title={title}
        allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
        allowFullScreen
      />
    </Frame>
  );
}

function Video({ src, poster, subtitles }: { src: string; poster?: string; subtitles?: string }) {
  const [failed, setFailed] = useState(false);
  return (
    <Frame className="look-player-frame">
      {failed ? (
        <div className="frame-center">This video can't be played here.</div>
      ) : (
        <video src={src} poster={poster} controls autoPlay playsInline crossOrigin="anonymous" onError={() => setFailed(true)}>
          {subtitles && <track kind="subtitles" src={subtitles} srcLang="en" label="Subtitles" default />}
        </video>
      )}
    </Frame>
  );
}

/** Plays the demo film; downloads it first (once) and shows the progress while it comes in. */
function LemoFilm({ item, lib, onLib }: { item: Extract<Item, { tab: "lemo" }>; lib: Library | null; onLib: (l: Library) => void }) {
  const style = lib?.lemo.find((s) => s.slug === item.v.slug) ?? item.v;
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const poster = style.poster ? urls.lemoPoster(style.slug) : undefined;
  const started = useRef(false);
  const [polls, setPolls] = useState(0);

  // Start the download once when the film is not here yet.
  useEffect(() => {
    if (style.film_cached || started.current) return;
    started.current = true;
    setError(null);
    api.downloadFilm(style.slug).then(() => api.library()).then(onLib).catch((e) => setError(errorText(e)));
  }, [style.slug, attempt]);

  // While it downloads, ask for the progress about once a second.
  const downloading = !style.film_cached && !error && !(style.download?.finished && style.download?.error);
  useEffect(() => {
    if (!downloading) return;
    let alive = true;
    const t = window.setTimeout(() => {
      api.library().then((l) => alive && onLib(l)).catch(() => {}).finally(() => alive && setPolls((n) => n + 1));
    }, 1000);
    return () => {
      alive = false;
      window.clearTimeout(t);
    };
  }, [downloading, polls, onLib]);

  const failure = error || (style.download?.finished && !style.film_cached ? style.download.error || "The download stopped." : null);
  const d = style.download;
  const share = d && d.total ? d.done / d.total : null;

  return (
    <>
      {style.film_cached ? (
        <Video src={urls.lemoFilm(style.slug)} poster={poster} subtitles={style.subtitles ? urls.lemoSubtitles(style.slug) : undefined} />
      ) : (
        <Frame src={poster} className="look-player-frame">
          <div className="look-player-wait">
            {failure ? (
              <>
                <b>The demo film didn't download</b>
                <small>{failure}</small>
                <Button size="sm" icon="refresh" onClick={() => { started.current = false; setError(null); setAttempt((n) => n + 1); }}>Try again</Button>
              </>
            ) : (
              <>
                <b>Getting the demo film…</b>
                <Progress value={share} />
                <small>{d ? (d.total ? `${bytes(d.done)} of ${bytes(d.total)}` : `${bytes(d.done)} so far`) : "Starting the download"} · only the first time</small>
              </>
            )}
          </div>
        </Frame>
      )}
      {style.line && <p className="look-player-line">{style.line}</p>}
      <p className="look-credit">{style.credit}</p>
    </>
  );
}
