// Keep in sync with installer/static-publish-request.py. Server validation is authoritative.
const component=/^(?:[A-Za-z0-9][A-Za-z0-9._-]{0,99}|\.[A-Za-z0-9][A-Za-z0-9._-]{0,98})$/;
const fileTypes=/\.(html|css|js|png|jpg|jpeg|gif|webp|ico|svg|woff|woff2|txt)$/;
const phpSuffix=/\.(?:php[0-9]*|phtml|pht|phar|phps)$/i;
export const hiddenPath=(path:string)=>path.split('/').some(part=>part.startsWith('.'));
export function validPath(value:string,directory=false){
 const pieces=value.split('/');
 return value.length<=240&&pieces.length<=8&&pieces.every(p=>component.test(p)&&!/[\r\n]/.test(p))&&(directory||(!phpSuffix.test(pieces[pieces.length-1])&&(hiddenPath(value)||fileTypes.test(value))));
}
export function canTransfer(source:string,destination:string){return !hiddenPath(source)||hiddenPath(destination);}
export const isText=(path:string)=>hiddenPath(path)||/\.(html|css|js|txt|svg)$/.test(path);
