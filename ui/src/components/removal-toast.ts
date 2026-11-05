import { toast } from "@/components/ui/toast";
import { showErrorToast } from "@/components/error-toast";

export function showRemovalToast(
  title: string,
  removal: Promise<boolean>,
  restore: (removal: Promise<boolean>) => Promise<void>,
) {
  let pending = false;
  let errorId: string | undefined;
  const id = toast.add({
    description: title,
    type: "success",
    timeout: 10000,
    actionProps: {
      children: "Undo",
      onClick: () => void undo(),
    },
  });
  void removal.then((saved) => {
    if (!saved) toast.close(id);
  });
  async function undo() {
    if (pending) return;
    pending = true;
    try {
      await restore(removal);
      toast.close(id);
      if (errorId) toast.close(errorId);
    } catch (failure) {
      toast.close(id);
      errorId = showErrorToast(
        failure instanceof Error ? failure : String(failure),
        {
          title: "Couldn’t undo removal",
          retry: () => void undo(),
        },
      );
    } finally {
      pending = false;
    }
  }
}
