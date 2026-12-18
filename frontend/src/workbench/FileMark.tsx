const formats = ["pdf", "docx", "xlsx", "pptx", "csv", "zip", "json", "png", "jpg", "jpeg"];

export default function FileMark({ name }: { name: string }) {
  const extension = name.split(".").pop()?.toLowerCase() ?? "";
  const format = formats.includes(extension) ? extension : "file";
  return (
    <span className={`file-mark format-${format}`} aria-hidden="true">
      <span>{format}</span>
    </span>
  );
}
