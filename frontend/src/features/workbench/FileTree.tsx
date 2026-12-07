import { Tree } from "antd";
import type { DataNode } from "antd/es/tree";
import type { FileRecord } from "../../api/types";
import { fileStatus } from "./presentation";
/** A display-only tree built from persisted relative paths and file IDs.
 * Identical names/versions never overwrite leaves. Selecting a leaf only opens
 * its real file preview; directory/label grouping does not change evidence.
 */
export default function FileTree({
  files,
  open,
}: {
  files: FileRecord[];
  open: (file: FileRecord) => void;
}) {
  const roots: DataNode[] = [];
  const folders = new Map<string, DataNode>();
  for (const file of files) {
    const path = file.relative_path || file.original_name;
    const parts = path.split("/").filter(Boolean);
    if (parts[parts.length - 1] !== file.original_name)
      parts.push(file.original_name);
    let children = roots;
    let key = file.source_kind;
    for (const title of [
      file.source_kind === "tender" ? "招标文件" : "材料文件",
      ...parts.slice(0, -1),
    ]) {
      key += "/" + title;
      let node = folders.get(key);
      if (!node) {
        node = { key: "folder:" + key, title, children: [], selectable: false };
        folders.set(key, node);
        children.push(node);
      }
      children = node.children!;
    }
    children.push({
      key: file.file_id,
      title: `${file.original_name} · 第 ${file.version_no} 版 · ${fileStatus(file).label}`,
      isLeaf: true,
    });
  }
  return (
    <Tree
      aria-label="原目录文件树"
      treeData={roots}
      defaultExpandAll
      onSelect={(keys) => {
        const file = files.find((f) => f.file_id === keys[0]);
        if (file) open(file);
      }}
    />
  );
}
