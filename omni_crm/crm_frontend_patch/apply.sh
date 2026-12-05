#!/usr/bin/env bash
# Áp (hoặc kiểm, hoặc gỡ) các patch giao diện của omni_crm lên app `crm` (V3-01 ADR 0016; V3-10 ADR 0028; ADR 0038).
#
#   apply.sh [--check] [--revert] [CRM_DIR]
#
# CRM_DIR mặc định: <bench>/apps/crm (bench suy từ vị trí của app omni_crm). Idempotent: patch đã áp thì thoát 0 không làm gì.
# Chỉ chạy trên đúng bản crm ghi trong CRM_VERSION; khác bản thì từ chối (không đoán).
# Chỉ sửa mã nguồn frontend (git apply). KHÔNG build: chạy build.sh sau đó.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Các patch áp theo thứ tự tên (0001 tab Zalo..., 0002 Marketing Hub - ADR 0028, 0003 bình luận Facebook - ADR 0038);
# gỡ theo thứ tự ngược lại. Patch sau được phép sửa tệp mà patch trước đã sửa (kiểm theo chuỗi, xem dưới).
mapfile -t PATCHES < <(ls "$HERE"/[0-9][0-9][0-9][0-9]-*.patch | sort)
read -r WANT_TAG WANT_SHA < "$HERE/CRM_VERSION"
MODE=apply
CRM_DIR=""
for arg in "$@"; do
  case "$arg" in
    --check) MODE=check ;;
    --revert) MODE=revert ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) CRM_DIR="$arg" ;;
  esac
done
if [ -z "$CRM_DIR" ]; then
  CRM_DIR="$(cd "$HERE/../../../crm" 2>/dev/null && pwd)" || { echo "Không suy ra được thư mục app crm; truyền CRM_DIR." >&2; exit 2; }
fi
[ -d "$CRM_DIR/.git" ] || [ -f "$CRM_DIR/.git" ] || { echo "$CRM_DIR không phải kho git của app crm." >&2; exit 2; }
cd "$CRM_DIR"

HEAD_SHA="$(git rev-parse HEAD)"
if [ "$HEAD_SHA" != "$WANT_SHA" ]; then
  echo "TỪ CHỐI: crm đang ở $HEAD_SHA, patch chỉ dành cho $WANT_TAG ($WANT_SHA)." >&2
  echo "Nâng cấp crm: gỡ patch trước (--revert), nâng cấp, rồi làm lại patch cho bản mới (xem README.md)." >&2
  exit 3
fi

applied() { git apply --reverse --check "$1" >/dev/null 2>&1; }

if [ "$MODE" = revert ]; then
  # Gỡ từ patch cuối về đầu: patch sau có thể sửa cùng tệp với patch trước (0003 thêm tab cạnh tab của 0001).
  for (( i=${#PATCHES[@]}-1; i>=0; i-- )); do
    P="${PATCHES[$i]}"; N="$(basename "$P")"
    if applied "$P"; then
      git apply --reverse "$P"
      echo "Đã gỡ $N khỏi mã nguồn crm."
    else
      echo "$N chưa được áp (hoặc mã đã bị sửa khác đi): bỏ qua." >&2
    fi
  done
  echo "Chạy build.sh để dựng lại giao diện."
  exit 0
fi

# Các patch xếp chồng: patch sau có thể sửa tệp patch trước đã sửa, mà `git apply` không xếp chồng được hai patch cùng
# một tệp trong một lần gọi, và kiểm riêng từng patch trên mã crm hiện tại thì sai (thiếu phần của patch trước). Vì vậy
# kiểm theo CHUỖI trên một bản sao tạm của các tệp liên quan (ngoài kho git, không đụng crm), rồi mới áp thật lần lượt.
touched() { git apply --numstat "$1" | awk '{print $3}'; }
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
snapshot() {
  rm -rf "$SANDBOX/t"
  mkdir -p "$SANDBOX/t"
  for P in "${PATCHES[@]}"; do touched "$P"; done | sort -u | while read -r f; do
    if [ -e "$f" ]; then
      mkdir -p "$SANDBOX/t/$(dirname "$f")"
      cp -p "$f" "$SANDBOX/t/$f"
    fi
  done
}
in_sandbox() { (cd "$SANDBOX/t" && GIT_CEILING_DIRECTORIES="$SANDBOX" git apply "$@"); }

# Patch nào đã áp: gỡ thử từ cuối về đầu trên bản sao.
snapshot
STATE=()
for (( i=${#PATCHES[@]}-1; i>=0; i-- )); do
  if in_sandbox --reverse --check "${PATCHES[$i]}" >/dev/null 2>&1; then
    in_sandbox --reverse "${PATCHES[$i]}"
    STATE[i]=1
  else
    STATE[i]=0
  fi
done
TODO=()
APPLIED_FILES=""
for i in "${!PATCHES[@]}"; do
  P="${PATCHES[$i]}"; N="$(basename "$P")"
  if [ "${STATE[$i]}" = 1 ]; then
    if [ "${#TODO[@]}" -gt 0 ]; then
      echo "TỪ CHỐI: $N đã áp nhưng patch trước nó chưa áp; gỡ hết (--revert) rồi áp lại theo thứ tự." >&2
      exit 6
    fi
    echo "$N đã được áp từ trước: không làm gì."
    APPLIED_FILES+="$(touched "$P")"$'\n'
    continue
  fi
  # Các tệp patch chạm vào không được có thay đổi chưa commit của người khác (trừ tệp do patch đã áp sửa).
  DIRTY="$(touched "$P" | grep -vxF -f <(printf '%s' "$APPLIED_FILES" | sed '/^$/d') \
    | xargs -r git status --porcelain --untracked-files=all -- || true)"
  if [ -n "$DIRTY" ]; then
    echo "TỪ CHỐI ($N): các tệp patch chạm tới đang có thay đổi chưa commit:" >&2
    echo "$DIRTY" >&2
    exit 4
  fi
  TODO+=("$P")
done
# Kiểm các patch còn lại theo thứ tự trên bản sao của trạng thái hiện tại.
snapshot
for P in "${TODO[@]}"; do
  if ! in_sandbox --check "$P"; then
    echo "TỪ CHỐI ($(basename "$P")): patch không khớp mã crm hiện tại (dù cùng commit). Không sửa gì." >&2
    exit 5
  fi
  in_sandbox "$P"
done
if [ "$MODE" = check ]; then
  echo "Kiểm xong: ${#TODO[@]} patch áp được sạch lên $WANT_TAG. (chưa sửa gì)"
  exit 0
fi
for P in "${TODO[@]}"; do
  git apply "$P"
  echo "Đã áp $(basename "$P") lên crm $WANT_TAG."
done
echo "Bước tiếp: build.sh"
