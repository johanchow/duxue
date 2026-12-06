import Image from 'next/image';

export function BrandLogo() {
  return (
    <span className="brand-logo" aria-hidden="true">
      <Image
        src="/images/zhiya-logo.png"
        alt=""
        fill
        sizes="96px"
        loading="eager"
        className="brand-logo-image"
      />
    </span>
  );
}
