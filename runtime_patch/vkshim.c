// vkshim (P3R): sustituye libvulkan.so para libnnsdk.so y reenvía las llamadas vk* al driver PanVK que el usuario deja
// en <datos>/gpu_driver/ (libvulkan_panfrost.so + meta.json). Sin ese archivo, o con <datos>/no_custom_driver, usa el
// libvulkan.so del sistema. Generado por tools/gen_vkshim.py a partir de las funciones vk* que usa el runtime.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <android/log.h>

#define N_SYMS 112
#define LOGI(...) __android_log_print(ANDROID_LOG_INFO, "vkshim", __VA_ARGS__)

__attribute__((visibility("hidden"))) void *g_tbl[N_SYMS];
static char g_status[1024] = "vkshim: sin iniciar";
__attribute__((visibility("default"))) const char *vkshim_status(void) { return g_status; }

#define STUB(i, name) \
    __attribute__((naked, visibility("default"))) void name(void) { \
        __asm__ volatile("adrp x16, g_tbl + " #i "*8\n" \
                         "ldr  x16, [x16, :lo12:g_tbl + " #i "*8]\n" \
                         "br   x16\n"); \
    }

STUB(0, vkAcquireNextImageKHR)
STUB(1, vkAllocateCommandBuffers)
STUB(2, vkAllocateDescriptorSets)
STUB(3, vkAllocateMemory)
STUB(4, vkBeginCommandBuffer)
STUB(5, vkBindBufferMemory)
STUB(6, vkBindImageMemory)
STUB(7, vkCmdBeginQuery)
STUB(8, vkCmdBeginRenderPass)
STUB(9, vkCmdBindDescriptorSets)
STUB(10, vkCmdBindIndexBuffer)
STUB(11, vkCmdBindPipeline)
STUB(12, vkCmdBindVertexBuffers)
STUB(13, vkCmdBlitImage)
STUB(14, vkCmdClearAttachments)
STUB(15, vkCmdClearColorImage)
STUB(16, vkCmdClearDepthStencilImage)
STUB(17, vkCmdCopyBuffer)
STUB(18, vkCmdCopyBufferToImage)
STUB(19, vkCmdCopyImage)
STUB(20, vkCmdCopyImageToBuffer)
STUB(21, vkCmdCopyQueryPoolResults)
STUB(22, vkCmdDispatch)
STUB(23, vkCmdDispatchIndirect)
STUB(24, vkCmdDraw)
STUB(25, vkCmdDrawIndexed)
STUB(26, vkCmdDrawIndexedIndirect)
STUB(27, vkCmdDrawIndirect)
STUB(28, vkCmdEndQuery)
STUB(29, vkCmdEndRenderPass)
STUB(30, vkCmdFillBuffer)
STUB(31, vkCmdPipelineBarrier)
STUB(32, vkCmdPushConstants)
STUB(33, vkCmdResetQueryPool)
STUB(34, vkCmdResolveImage)
STUB(35, vkCmdSetBlendConstants)
STUB(36, vkCmdSetScissor)
STUB(37, vkCmdSetStencilCompareMask)
STUB(38, vkCmdSetStencilReference)
STUB(39, vkCmdSetStencilWriteMask)
STUB(40, vkCmdSetViewport)
STUB(41, vkCmdWriteTimestamp)
STUB(42, vkCreateAndroidSurfaceKHR)
STUB(43, vkCreateBuffer)
STUB(44, vkCreateBufferView)
STUB(45, vkCreateCommandPool)
STUB(46, vkCreateComputePipelines)
STUB(47, vkCreateDescriptorPool)
STUB(48, vkCreateDescriptorSetLayout)
STUB(49, vkCreateDevice)
STUB(50, vkCreateFence)
STUB(51, vkCreateFramebuffer)
STUB(52, vkCreateGraphicsPipelines)
STUB(53, vkCreateImage)
STUB(54, vkCreateImageView)
STUB(55, vkCreateInstance)
STUB(56, vkCreatePipelineCache)
STUB(57, vkCreatePipelineLayout)
STUB(58, vkCreateQueryPool)
STUB(59, vkCreateRenderPass)
STUB(60, vkCreateSampler)
STUB(61, vkCreateSemaphore)
STUB(62, vkCreateShaderModule)
STUB(63, vkCreateSwapchainKHR)
STUB(64, vkDestroyBuffer)
STUB(65, vkDestroyBufferView)
STUB(66, vkDestroyDescriptorPool)
STUB(67, vkDestroyDescriptorSetLayout)
STUB(68, vkDestroyFramebuffer)
STUB(69, vkDestroyImage)
STUB(70, vkDestroyImageView)
STUB(71, vkDestroyPipeline)
STUB(72, vkDestroyPipelineCache)
STUB(73, vkDestroyPipelineLayout)
STUB(74, vkDestroySampler)
STUB(75, vkDestroyShaderModule)
STUB(76, vkDestroySurfaceKHR)
STUB(77, vkDestroySwapchainKHR)
STUB(78, vkEndCommandBuffer)
STUB(79, vkEnumerateDeviceExtensionProperties)
STUB(80, vkEnumeratePhysicalDevices)
STUB(81, vkFreeMemory)
STUB(82, vkGetBufferMemoryRequirements)
STUB(83, vkGetDeviceProcAddr)
STUB(84, vkGetDeviceQueue)
STUB(85, vkGetFenceStatus)
STUB(86, vkGetImageMemoryRequirements)
STUB(87, vkGetInstanceProcAddr)
STUB(88, vkGetPhysicalDeviceFeatures)
STUB(89, vkGetPhysicalDeviceFeatures2)
STUB(90, vkGetPhysicalDeviceFormatProperties)
STUB(91, vkGetPhysicalDeviceMemoryProperties)
STUB(92, vkGetPhysicalDeviceProperties)
STUB(93, vkGetPhysicalDeviceProperties2)
STUB(94, vkGetPhysicalDeviceQueueFamilyProperties)
STUB(95, vkGetPhysicalDeviceSurfaceCapabilitiesKHR)
STUB(96, vkGetPhysicalDeviceSurfaceFormatsKHR)
STUB(97, vkGetPipelineCacheData)
STUB(98, vkGetQueryPoolResults)
STUB(99, vkGetSwapchainImagesKHR)
STUB(100, vkInvalidateMappedMemoryRanges)
STUB(101, vkMapMemory)
STUB(102, vkMergePipelineCaches)
STUB(103, vkQueuePresentKHR)
STUB(104, vkQueueSubmit)
STUB(105, vkQueueWaitIdle)
STUB(106, vkResetCommandBuffer)
STUB(107, vkResetDescriptorPool)
STUB(108, vkResetFences)
STUB(109, vkUnmapMemory)
STUB(110, vkUpdateDescriptorSets)
STUB(111, vkWaitForFences)

static const char *const k_names[N_SYMS] = {
    "vkAcquireNextImageKHR",
    "vkAllocateCommandBuffers",
    "vkAllocateDescriptorSets",
    "vkAllocateMemory",
    "vkBeginCommandBuffer",
    "vkBindBufferMemory",
    "vkBindImageMemory",
    "vkCmdBeginQuery",
    "vkCmdBeginRenderPass",
    "vkCmdBindDescriptorSets",
    "vkCmdBindIndexBuffer",
    "vkCmdBindPipeline",
    "vkCmdBindVertexBuffers",
    "vkCmdBlitImage",
    "vkCmdClearAttachments",
    "vkCmdClearColorImage",
    "vkCmdClearDepthStencilImage",
    "vkCmdCopyBuffer",
    "vkCmdCopyBufferToImage",
    "vkCmdCopyImage",
    "vkCmdCopyImageToBuffer",
    "vkCmdCopyQueryPoolResults",
    "vkCmdDispatch",
    "vkCmdDispatchIndirect",
    "vkCmdDraw",
    "vkCmdDrawIndexed",
    "vkCmdDrawIndexedIndirect",
    "vkCmdDrawIndirect",
    "vkCmdEndQuery",
    "vkCmdEndRenderPass",
    "vkCmdFillBuffer",
    "vkCmdPipelineBarrier",
    "vkCmdPushConstants",
    "vkCmdResetQueryPool",
    "vkCmdResolveImage",
    "vkCmdSetBlendConstants",
    "vkCmdSetScissor",
    "vkCmdSetStencilCompareMask",
    "vkCmdSetStencilReference",
    "vkCmdSetStencilWriteMask",
    "vkCmdSetViewport",
    "vkCmdWriteTimestamp",
    "vkCreateAndroidSurfaceKHR",
    "vkCreateBuffer",
    "vkCreateBufferView",
    "vkCreateCommandPool",
    "vkCreateComputePipelines",
    "vkCreateDescriptorPool",
    "vkCreateDescriptorSetLayout",
    "vkCreateDevice",
    "vkCreateFence",
    "vkCreateFramebuffer",
    "vkCreateGraphicsPipelines",
    "vkCreateImage",
    "vkCreateImageView",
    "vkCreateInstance",
    "vkCreatePipelineCache",
    "vkCreatePipelineLayout",
    "vkCreateQueryPool",
    "vkCreateRenderPass",
    "vkCreateSampler",
    "vkCreateSemaphore",
    "vkCreateShaderModule",
    "vkCreateSwapchainKHR",
    "vkDestroyBuffer",
    "vkDestroyBufferView",
    "vkDestroyDescriptorPool",
    "vkDestroyDescriptorSetLayout",
    "vkDestroyFramebuffer",
    "vkDestroyImage",
    "vkDestroyImageView",
    "vkDestroyPipeline",
    "vkDestroyPipelineCache",
    "vkDestroyPipelineLayout",
    "vkDestroySampler",
    "vkDestroyShaderModule",
    "vkDestroySurfaceKHR",
    "vkDestroySwapchainKHR",
    "vkEndCommandBuffer",
    "vkEnumerateDeviceExtensionProperties",
    "vkEnumeratePhysicalDevices",
    "vkFreeMemory",
    "vkGetBufferMemoryRequirements",
    "vkGetDeviceProcAddr",
    "vkGetDeviceQueue",
    "vkGetFenceStatus",
    "vkGetImageMemoryRequirements",
    "vkGetInstanceProcAddr",
    "vkGetPhysicalDeviceFeatures",
    "vkGetPhysicalDeviceFeatures2",
    "vkGetPhysicalDeviceFormatProperties",
    "vkGetPhysicalDeviceMemoryProperties",
    "vkGetPhysicalDeviceProperties",
    "vkGetPhysicalDeviceProperties2",
    "vkGetPhysicalDeviceQueueFamilyProperties",
    "vkGetPhysicalDeviceSurfaceCapabilitiesKHR",
    "vkGetPhysicalDeviceSurfaceFormatsKHR",
    "vkGetPipelineCacheData",
    "vkGetQueryPoolResults",
    "vkGetSwapchainImagesKHR",
    "vkInvalidateMappedMemoryRanges",
    "vkMapMemory",
    "vkMergePipelineCaches",
    "vkQueuePresentKHR",
    "vkQueueSubmit",
    "vkQueueWaitIdle",
    "vkResetCommandBuffer",
    "vkResetDescriptorPool",
    "vkResetFences",
    "vkUnmapMemory",
    "vkUpdateDescriptorSets",
    "vkWaitForFences",
};

static void missing(void) {
    LOGI("funcion Vulkan no encontrada en el driver");
    abort();
}

static int exists(const char *p) { return access(p, F_OK) == 0; }

static long fsize(const char *p) {
    struct stat st;
    return stat(p, &st) == 0 ? (long)st.st_size : -1;
}

static int copy_file(const char *src, const char *dst) {
    char tmp[1100];
    snprintf(tmp, sizeof tmp, "%s.tmp", dst);
    FILE *a = fopen(src, "rb");
    if (!a) return 0;
    FILE *b = fopen(tmp, "wb");
    if (!b) { fclose(a); return 0; }
    char buf[65536];
    size_t n;
    int ok = 1;
    while ((n = fread(buf, 1, sizeof buf, a)) > 0)
        if (fwrite(buf, 1, n, b) != n) { ok = 0; break; }
    fclose(a);
    if (fclose(b) != 0) ok = 0;
    if (!ok) { unlink(tmp); return 0; }
    chmod(tmp, 0755);
    return rename(tmp, dst) == 0;
}

static const char *data_dir(char *out, size_t n) {
    const char *cands[] = {getenv("NIER_DATA"), "/storage/emulated/0/P3R_Extracted", "/sdcard/P3R_Extracted"};
    for (int i = 0; i < 3; i++) {
        if (!cands[i] || !cands[i][0]) continue;
        char probe[700];
        snprintf(probe, sizeof probe, "%s/gpu_driver/libvulkan_panfrost.so", cands[i]);
        char off[700];
        snprintf(off, sizeof off, "%s/no_custom_driver", cands[i]);
        if (exists(probe) || exists(off) || i == 0) { snprintf(out, n, "%s", cands[i]); return out; }
    }
    return NULL;
}

static void *open_custom_driver(void) {
    char data[600];
    if (!data_dir(data, sizeof data)) { snprintf(g_status, sizeof g_status, "vkshim: sin carpeta de datos, driver del sistema"); return NULL; }
    char off[700];
    snprintf(off, sizeof off, "%s/no_custom_driver", data);
    if (exists(off) || exists("/sdcard/NieR/no_custom_driver")) {
        snprintf(g_status, sizeof g_status, "vkshim: interruptor no_custom_driver, driver del sistema");
        return NULL;
    }
    char src[700];
    snprintf(src, sizeof src, "%s/gpu_driver/libvulkan_panfrost.so", data);
    if (!exists(src)) { snprintf(g_status, sizeof g_status, "vkshim: no hay %s, driver del sistema", src); return NULL; }

    char pkg[256] = {0};
    FILE *f = fopen("/proc/self/cmdline", "r");
    if (f) { fread(pkg, 1, sizeof pkg - 1, f); fclose(f); }
    if (!pkg[0] || strchr(pkg, '/')) { snprintf(g_status, sizeof g_status, "vkshim: paquete desconocido"); return NULL; }
    char root[600], dst[700];
    snprintf(root, sizeof root, "/data/data/%s/files", pkg);
    mkdir(root, 0700);
    snprintf(root, sizeof root, "/data/data/%s/files/gpu_driver", pkg);
    mkdir(root, 0700);
    snprintf(dst, sizeof dst, "%s/libvulkan_panfrost.so", root);
    long ss = fsize(src), ds = fsize(dst);
    int copied = 0;
    if (ss <= 0) { snprintf(g_status, sizeof g_status, "vkshim: %s vacio", src); return NULL; }
    if (ss != ds) {
        if (!copy_file(src, dst)) {
            snprintf(g_status, sizeof g_status, "vkshim: no se pudo copiar el driver a %s (errno %d), driver del sistema", dst, errno);
            return NULL;
        }
        copied = 1;
    }
    void *h = dlopen(dst, RTLD_NOW | RTLD_LOCAL);
    if (!h) {
        snprintf(g_status, sizeof g_status, "vkshim: dlopen %s fallo: %s", dst, dlerror());
        return NULL;
    }
    snprintf(g_status, sizeof g_status, "vkshim: driver PanVK cargado desde %s (%ld bytes%s)", dst, ss, copied ? ", copiado ahora" : "");
    return h;
}

__attribute__((constructor)) static void vkshim_init(void) {
    void *h = open_custom_driver();
    if (!h) {
        char tail[512];
        snprintf(tail, sizeof tail, "%s", g_status);
        h = dlopen("libvulkan.so", RTLD_NOW | RTLD_LOCAL);
        snprintf(g_status, sizeof g_status, "%s; libvulkan.so del sistema -> %p", tail, h);
    }
    LOGI("%s", g_status);
    typedef void *(*icd_gipa_t)(void *, const char *);
    icd_gipa_t icd = h ? (icd_gipa_t)dlsym(h, "vk_icdGetInstanceProcAddr") : NULL;
    for (int i = 0; i < N_SYMS; i++) {
        void *p = h ? dlsym(h, k_names[i]) : NULL;
        if (!p && icd) p = icd(NULL, k_names[i]);
        g_tbl[i] = p ? p : (void *)&missing;
    }
}
