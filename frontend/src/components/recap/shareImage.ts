/**
 * @fileoverview Turns the recap's share graphic into a PNG in the browser, then shares or downloads
 * it. Safari shapes most of this: images and fonts are inlined up front because it can draw the
 * capture before they load, and `navigator.share` only opens straight from a tap, so render the
 * image before the user reaches the button.
 */
import { toBlob } from 'html-to-image';
import displayUrl from '../../assets/fonts/HelveticaNeueCondensedHeavyOblique.otf?url';
import uprightUrl from '../../assets/fonts/HelveticaNeueBoldCondensed.ttf?url';
import interUrl from '@fontsource-variable/inter/files/inter-latin-wght-normal.woff2?url';

/** Pixel size of the graphic: 4:5, a feed post. */
export const SHARE_SIZE = { width: 1080, height: 1350 };

/** The faces the graphic uses, under the names in index.css */
const FONTS = [
    { family: 'ShowdownDisplay', url: displayUrl, weight: '400 900' },
    { family: 'ShowdownDisplayUpright', url: uprightUrl, weight: '400 900' },
    { family: 'Inter Variable', url: interUrl, weight: '100 900' },
];

/** `reload` skips any copy the browser cached for a plain `<img>`, which may lack CORS headers. */
export async function toDataUrl(src: string): Promise<string> {
    const response = await fetch(src, { cache: 'reload' });
    if (!response.ok) throw new Error(`Image request failed: ${response.status}`);
    const blob = await response.blob();
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result as string);
        reader.onerror = () => reject(reader.error ?? new Error('Image could not be read'));
        reader.readAsDataURL(blob);
    });
}

let fontCss: Promise<string> | null = null;

function embeddedFontCss(): Promise<string> {
    fontCss ??= Promise.all(FONTS.map(async ({ family, url, weight }) =>
        `@font-face{font-family:'${family}';font-weight:${weight};src:url(${await toDataUrl(url)});}`,
    )).then(rules => rules.join('\n')).catch(error => {
        fontCss = null;
        throw error;
    });
    return fontCss;
}

/** One capture of the graphic at its own size. */
async function captureGraphic(node: HTMLElement): Promise<Blob> {
    const [fontEmbedCSS] = await Promise.all([
        embeddedFontCss(),
        ...FONTS.map(({ family }) => document.fonts.load(`16px '${family}'`)),
        ...Array.from(node.querySelectorAll('img'), image => image.decode()),
    ]);
    const blob = await toBlob(node, { fontEmbedCSS, pixelRatio: 1, width: node.offsetWidth, height: node.offsetHeight });
    if (!blob) throw new Error('The browser returned an empty image');
    return blob;
}

const MIN_CAPTURES = 3;
const MAX_CAPTURES = 6;

/** The graphic as a PNG. Safari's first capture can come out without its images, so this captures a
 *  few times and keeps going until two in a row match. */
export async function renderShareImage(node: HTMLElement): Promise<Blob> {
    let previous = await captureGraphic(node);
    for (let captures = 2; ; captures++) {
        const blob = await captureGraphic(node);
        if (captures >= MAX_CAPTURES || (captures >= MIN_CAPTURES && blob.size === previous.size)) return blob;
        previous = blob;
    }
}

export function canShareFile(file: File): boolean {
    return typeof navigator.canShare === 'function' && navigator.canShare({ files: [file] });
}

/** Opens the share sheet. Call it directly from a tap. Files only: a title or text makes iOS share an
 *  extra text item next to the image. Returns false if the user closed the sheet. */
export async function shareFile(file: File): Promise<boolean> {
    try {
        await navigator.share({ files: [file] });
        return true;
    } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') return false;
        throw error;
    }
}

export const canCopyImage = () => typeof ClipboardItem !== 'undefined' && !!navigator.clipboard?.write;

/** Puts a PNG on the clipboard. Call it directly from a tap. */
export const copyImage = (file: File) => navigator.clipboard.write([new ClipboardItem({ 'image/png': file })]);

export function downloadFile(file: File): void {
    const url = URL.createObjectURL(file);
    const link = document.createElement('a');
    link.href = url;
    link.download = file.name;
    link.click();
    // Safari reads the blob after the click returns
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
