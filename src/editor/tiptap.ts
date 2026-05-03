import StarterKit from '@tiptap/starter-kit';
import { useEditor } from '@tiptap/vue-3';

/**
 * 协作台讨论区编辑器：不在逐键事务中打 WebSocket 锚点，仅在失焦时同步草稿快照。
 */
export function useAnchoredEditor(options: {
  initialHtml: string;
  getAudioOffsetMs?: () => number;
  onComposeUpdate?: (payload: { html: string; audioOffsetMs: number }) => void;
  onComposeBlur?: (payload: { html: string; audioOffsetMs: number }) => void;
}) {
  const readMs = () => options.getAudioOffsetMs?.() ?? 0;

  return useEditor({
    content: options.initialHtml,
    extensions: [StarterKit],
    editorProps: {
      attributes: {
        class: 'tiptap-editor-root',
      },
    },
    onUpdate({ editor }) {
      options.onComposeUpdate?.({ html: editor.getHTML(), audioOffsetMs: readMs() });
    },
    onBlur({ editor }) {
      options.onComposeBlur?.({ html: editor.getHTML(), audioOffsetMs: readMs() });
    },
  });
}
