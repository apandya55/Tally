import Image from 'next/image';

export function Brand() {
  return <>
    <Image className="brand-mark" src="/icon.svg" alt="" width={36} height={36} loading="eager" />
    <span>Tally</span>
  </>;
}
