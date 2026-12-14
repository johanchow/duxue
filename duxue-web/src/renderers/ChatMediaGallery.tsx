import { parseChatMediaList, type ChatMediaItem } from '../api/chat-media';
import { useI18n } from '../i18n';
import { ImagePreview } from '../MaterialPreview';

function MediaSourceFooter({ item }: { item: ChatMediaItem }) {
  const { pick } = useI18n();
  if (!item.title && !item.sourceTitle && !item.sourceUrl) return null;
  return (
    <div className="chat-media-meta">
      {item.title && <span className="chat-media-title">{item.title}</span>}
      {item.sourceUrl ? (
        <a
          className="chat-media-source"
          href={item.sourceUrl}
          target="_blank"
          rel="noopener noreferrer"
        >
          {pick('来源：', 'Source: ')}{item.sourceTitle || item.sourceUrl}
        </a>
      ) : (
        item.sourceTitle && <span className="chat-media-source">{pick('来源：', 'Source: ')}{item.sourceTitle}</span>
      )}
    </div>
  );
}

export function ChatMediaGallery({ media }: { media: unknown }) {
  const { pick } = useI18n();
  const items = parseChatMediaList(media);
  if (!items.length) return null;

  return (
    <div className="chat-media-gallery" role="region" aria-label={pick('对话参考媒体', 'Reference media')}>
      {items.map((item, idx) => {
        if (item.kind === 'image' && item.url) {
          return (
            <figure className="chat-media-card chat-media-image" key={idx}>
              <ImagePreview src={item.url} alt={item.title || item.sourceTitle || pick('参考图片', 'Reference image')} />
              <figcaption>
                <MediaSourceFooter item={item} />
              </figcaption>
            </figure>
          );
        }
        if (item.kind === 'audio' && item.url) {
          return (
            <div className="chat-media-card chat-media-audio" key={idx}>
              <audio controls preload="metadata" src={item.url} />
              <MediaSourceFooter item={item} />
            </div>
          );
        }
        if (item.kind === 'video' && item.url) {
          return (
            <div className="chat-media-card chat-media-video" key={idx}>
              <video
                controls
                preload="metadata"
                poster={item.posterUrl}
                src={item.url}
                style={{ maxWidth: '100%', borderRadius: 8 }}
              />
              <MediaSourceFooter item={item} />
            </div>
          );
        }
        return (
          <div className="chat-media-card chat-media-fallback" key={idx}>
            <MediaSourceFooter item={item} />
          </div>
        );
      })}
    </div>
  );
}
