// components/PPTSlidePreview.tsx - 单页幻灯片预览组件
"use client";
import { useState, memo } from "react";

interface SlideData {
  slide_number: number;
  layout_type?: string;
  // 标题字段兼容多种命名
  title?: string;
  heading?: string;
  subtitle?: string;
  // 内容要点字段兼容多种命名
  bullets?: string[];
  content_points?: string[];
  points?: string[];
  // python-pptx 原生格式（新架构，优先级最高）
  shapes?: ShapeItem[];
  // 视觉提示字段兼容多种命名（旧架构）
  visual_hint?: string;
  visual_suggestions?: any;
  // 结构化视觉元素（旧架构，向后兼容）
  visual_elements?: VisualElement[];
}

// python-pptx 原生格式的形状项
type ShapeItem = 
  | RectShape
  | TextBoxShape
  | BulletListShape
  | ImagePlaceholderShape
  | GenericShape;

interface RectShape {
  shape_type: 'rectangle' | 'rounded_rect' | 'rounded_rectangle' | 'oval';
  left?: number; top?: number; width?: number; height?: number;
  position?: { x: number; y: number };
  size?: { width: number; height: number };
  fill_color?: string;
  line_color?: string | null;
  line_width?: number;
  transparency?: number;
  text?: string;
  font_size?: number;
}

interface TextBoxShape {
  shape_type: 'textbox';
  left?: number; top?: number; width?: number; height?: number;
  position?: { x: number; y: number };
  size?: { width: number; height: number };
  paragraphs?: ParagraphItem[];
  content?: string;
  font_size?: number;
  color?: string;
}

interface ParagraphItem {
  text: string;
  font_size?: number;
  bold?: boolean;
  italic?: boolean;
  color?: string;
  alignment?: 'left' | 'center' | 'right';
  level?: number;
}

interface BulletListShape {
  shape_type: 'bullet_list';
  left?: number; top?: number; width?: number; height?: number;
  position?: { x: number; y: number };
  size?: { width: number; height: number };
  items?: Array<{ text: string; level?: number; font_size?: number }>;
  bullet_char?: string;
  color?: string;
}

interface ImagePlaceholderShape {
  shape_type: 'image_placeholder';
  left?: number; top?: number; width?: number; height?: number;
  position?: { x: number; y: number };
  size?: { width: number; height: number };
  label?: string;
}

interface GenericShape {
  shape_type: 'triangle' | 'star' | 'arrow' | 'right_arrow' | 'left_arrow' | 'up_arrow' | 'down_arrow' | 'chevron' | 'hexagon' | 'pentagon';
  left?: number; top?: number; width?: number; height?: number;
  position?: { x: number; y: number };
  size?: { width: number; height: number };
  fill_color?: string;
  line_color?: string | null;
}

// 结构化视觉元素类型定义
type VisualElement = 
  | BackgroundBlock
  | Shape
  | TextBox
  | DecorativeLine
  | ImagePlaceholder
  | BulletList;

interface Position {
  x: number;
  y: number;
}

interface Size {
  width: number;
  height: number;
}

interface ElementStyle {
  fill_color?: string;
  line_color?: string | null;
  line_width?: number;
  width?: number; // 装饰线宽度
  transparency?: number;
  font_size?: number;
  font_weight?: 'normal' | 'bold';
  color?: string;
  alignment?: 'left' | 'center' | 'right';
  border_color?: string | null;
  border_width?: number;
  bullet_char?: string;
  layer?: 'bottom' | 'top';
}

interface BackgroundBlock {
  type: 'background_block';
  position: Position;
  size: Size;
  style: ElementStyle;
}

interface Shape {
  type: 'shape';
  shape_type: 'rectangle' | 'oval' | 'triangle' | 'star' | 'arrow' | 'hexagon';
  position: Position;
  size: Size;
  style: ElementStyle;
}

interface TextBox {
  type: 'text_box';
  content: string;
  position: Position;
  size: Size;
  style: ElementStyle;
}

interface DecorativeLine {
  type: 'decorative_line';
  start: Position;
  end: Position;
  style: ElementStyle;
}

interface ImagePlaceholder {
  type: 'image_placeholder';
  label: string;
  position: Position;
  size: Size;
  style: ElementStyle;
}

interface BulletItem {
  text: string;
  level: number;
}

interface BulletList {
  type: 'bullet_list';
  items: BulletItem[];
  position: Position;
  size: Size;
  style: ElementStyle;
}

interface PPTSlidePreviewProps {
  slide: SlideData;
  themeStyle?: string;
  isActive?: boolean;
  onClick?: () => void;
  mode?: 'thumbnail' | 'full'; // 新增:缩略图模式或完整预览模式
}

// 使用memo优化性能,避免不必要的重渲染
const PPT_CANVAS_WIDTH = 13.33;
const PPT_CANVAS_HEIGHT = 7.5;

interface PreviewThemeColors {
  backgroundGradient: string;
  accent: string;
  title: string;
  secondary: string;
  surface: string;
  surfaceAlt: string;
  body: string;
  badge: string;
  badgeText: string;
  activeDot: string;
  activeRing: string;
  isDark: boolean;
}

const PPTSlidePreview = memo(function PPTSlidePreview({ 
  slide, 
  themeStyle = "", 
  isActive = false,
  onClick,
  mode = 'full' // 默认完整预览模式
}: PPTSlidePreviewProps) {
  // 解析主题配色（10套预设完整映射）
  const getThemeColors = (): PreviewThemeColors => {
    if (themeStyle.includes("科技蓝")) {
      return { backgroundGradient: "linear-gradient(135deg, #1e3a8a, #312e81)", accent: "#06b6d4", title: "#ffffff", secondary: "#a5f3fc", surface: "#1e293b", surfaceAlt: "rgba(51, 65, 85, 0.5)", body: "#d1d5db", badge: "#0891b2", badgeText: "#ffffff", activeDot: "#22c55e", activeRing: "#06b6d4", isDark: true };
    }
    if (themeStyle.includes("深空蓝") || themeStyle.includes("深蓝")) {
      return { backgroundGradient: "linear-gradient(135deg, #0f172a, #111827)", accent: "#06b6d4", title: "#ffffff", secondary: "#a5f3fc", surface: "#1e293b", surfaceAlt: "rgba(51, 65, 85, 0.5)", body: "#d1d5db", badge: "#0891b2", badgeText: "#ffffff", activeDot: "#22c55e", activeRing: "#06b6d4", isDark: true };
    }
    if (themeStyle.includes("海洋蓝")) {
      return { backgroundGradient: "linear-gradient(135deg, #e0f2fe, #eff6ff)", accent: "#0ea5e9", title: "#0c4a6e", secondary: "#0284c7", surface: "#ffffff", surfaceAlt: "#f8fafc", body: "#334155", badge: "#0ea5e9", badgeText: "#ffffff", activeDot: "#22c55e", activeRing: "#0ea5e9", isDark: false };
    }
    if (themeStyle.includes("紫罗兰")) {
      return { backgroundGradient: "linear-gradient(135deg, #f3e8ff, #fdf4ff)", accent: "#7c3aed", title: "#581c87", secondary: "#9333ea", surface: "#ffffff", surfaceAlt: "#faf5ff", body: "#4b5563", badge: "#7c3aed", badgeText: "#ffffff", activeDot: "#22c55e", activeRing: "#7c3aed", isDark: false };
    }
    if (themeStyle.includes("森林绿")) {
      return { backgroundGradient: "linear-gradient(135deg, #d1fae5, #f0fdf4)", accent: "#059669", title: "#064e3b", secondary: "#047857", surface: "#ffffff", surfaceAlt: "#f0fdf4", body: "#374151", badge: "#059669", badgeText: "#ffffff", activeDot: "#22c55e", activeRing: "#059669", isDark: false };
    }
    if (themeStyle.includes("珊瑚红")) {
      return { backgroundGradient: "linear-gradient(135deg, #fee2e2, #fff7ed)", accent: "#ef4444", title: "#7f1d1d", secondary: "#dc2626", surface: "#ffffff", surfaceAlt: "#fff7ed", body: "#4b5563", badge: "#ef4444", badgeText: "#ffffff", activeDot: "#22c55e", activeRing: "#ef4444", isDark: false };
    }
    if (themeStyle.includes("琥珀")) {
      return { backgroundGradient: "linear-gradient(135deg, #fef3c7, #fefce8)", accent: "#d97706", title: "#78350f", secondary: "#b45309", surface: "#ffffff", surfaceAlt: "#fffbeb", body: "#4b5563", badge: "#d97706", badgeText: "#ffffff", activeDot: "#22c55e", activeRing: "#d97706", isDark: false };
    }
    if (themeStyle.includes("日落橙")) {
      return { backgroundGradient: "linear-gradient(135deg, #ffedd5, #fefce8)", accent: "#f97316", title: "#7c2d12", secondary: "#ea580c", surface: "#ffffff", surfaceAlt: "#fff7ed", body: "#4b5563", badge: "#f97316", badgeText: "#ffffff", activeDot: "#22c55e", activeRing: "#f97316", isDark: false };
    }
    if (themeStyle.includes("极简灰")) {
      return { backgroundGradient: "linear-gradient(135deg, #f3f4f6, #ffffff)", accent: "#6b7280", title: "#111827", secondary: "#4b5563", surface: "#ffffff", surfaceAlt: "#f9fafb", body: "#4b5563", badge: "#6b7280", badgeText: "#ffffff", activeDot: "#22c55e", activeRing: "#6b7280", isDark: false };
    }
    if (themeStyle.includes("暗黑")) {
      return { backgroundGradient: "linear-gradient(135deg, #111827, #000000)", accent: "#3b82f6", title: "#ffffff", secondary: "#d1d5db", surface: "#1e293b", surfaceAlt: "rgba(51, 65, 85, 0.5)", body: "#d1d5db", badge: "#3b82f6", badgeText: "#ffffff", activeDot: "#22c55e", activeRing: "#3b82f6", isDark: true };
    }
    // 默认配色
    return { backgroundGradient: "linear-gradient(135deg, #ffffff, #f9fafb)", accent: "#9333ea", title: "#111827", secondary: "#4b5563", surface: "#ffffff", surfaceAlt: "#f9fafb", body: "#4b5563", badge: "#9333ea", badgeText: "#ffffff", activeDot: "#22c55e", activeRing: "#9333ea", isDark: false };
  };

  const colors = getThemeColors();
  const isDark = colors.isDark;
  
  // 根据模式调整样式 - 使用相对缩放而非绝对像素
  const isThumbnail = mode === 'thumbnail';
  
  // 缩略图模式: 优化字体大小和间距,确保可读性和内容完整性
  const scale = isThumbnail ? 0.75 : 1;
  const baseFontSize = isThumbnail ? 'text-[11px]' : 'text-sm';
  const titleFontSize = isThumbnail ? 'text-xs' : 'text-xl';
  const headingFontSize = isThumbnail ? 'text-sm' : 'text-2xl';
  const paddingClass = isThumbnail ? 'p-3' : 'p-6';
  const spacingClass = isThumbnail ? 'space-y-1.5' : 'space-y-3';

  // 辅助函数:获取标题(兼容多种字段名)
  const getTitle = () => {
    return slide.title || slide.heading || "";
  };

  // 辅助函数:获取要点列表(兼容多种字段名)
  const getBullets = (): string[] => {
    const bullets = slide.bullets || slide.content_points || slide.points;
    // 防御性检查：确保返回的是数组
    return Array.isArray(bullets) ? bullets : [];
  };

  // python-pptx 原生 shapes 辅助函数
  const hasTitleInShapes = (): boolean => {
    if (!slide.shapes || !Array.isArray(slide.shapes)) return false;
    const titleText = getTitle();
    if (!titleText) return false;
    return slide.shapes.some(el => 
      el.shape_type === 'textbox' && (
        ('content' in el && typeof el.content === 'string' && el.content.includes(titleText)) ||
        (el as any).paragraphs?.some((p: { text: string }) => p.text.includes(titleText))
      )
    );
  };

  const hasSubtitleInShapes = (): boolean => {
    if (!slide.shapes || !Array.isArray(slide.shapes) || !slide.subtitle) return false;
    return slide.shapes.some(el => 
      el.shape_type === 'textbox' && (
        ('content' in el && typeof el.content === 'string' && el.content.includes(slide.subtitle!)) ||
        (el as any).paragraphs?.some((p: { text: string }) => p.text.includes(slide.subtitle!))
      )
    );
  };

  const hasBulletsInShapes = (): boolean => {
    if (!slide.shapes || !Array.isArray(slide.shapes)) return false;
    const hasBulletList = slide.shapes.some(el => el.shape_type === 'bullet_list');
    if (hasBulletList) return true;
    const bullets = getBullets();
    if (bullets.length === 0) return false;
    const textBoxes = slide.shapes.filter(e => e.shape_type === 'textbox' && ('content' in e || (e as any).paragraphs));
    for (const tb of textBoxes) {
      const content = 'content' in tb ? tb.content : ((tb as any).paragraphs?.map((p: { text: string }) => p.text).join('\n') || '');
      const matchCount = bullets.filter(b => content.includes(b)).length;
      if (matchCount >= bullets.length * 0.5) return true;
    }
    return false;
  };

  // python-pptx 原生 shapes 渲染函数
  const renderShapes = () => {
    if (!slide.shapes || !Array.isArray(slide.shapes)) return null;
    return (
      <div className="absolute inset-0 pointer-events-none">
        {slide.shapes.map((shape, idx) => {
          if (!shape || !shape.shape_type) return null;
          try {
            switch (shape.shape_type) {
              case 'rectangle':
              case 'rounded_rect':
              case 'rounded_rectangle':
                return renderRectShape(shape as RectShape, idx);
              case 'oval':
                return renderOvalShape(shape as RectShape, idx);
              case 'textbox':
                return renderTextBoxFromShapes(shape as TextBoxShape, idx);
              case 'bullet_list':
                return renderBulletListFromShapes(shape as BulletListShape, idx);
              case 'image_placeholder':
                return renderImagePlaceholderFromShapes(shape as ImagePlaceholderShape, idx);
              default:
                return renderGenericShape(shape as GenericShape, idx);
            }
          } catch (error) {
            console.error('❌ Error rendering shape:', error, shape);
            return null;
          }
        })}
      </div>
    );
  };

  const getShapePosition = (shape: any): { x: number; y: number; w: number; h: number } => {
    if (shape.left !== undefined) {
      return { x: shape.left, y: shape.top || 0, w: shape.width || 10, h: shape.height || 7.5 };
    }
    const pos = shape.position || {};
    const size = shape.size || {};
    return { x: pos.x ?? 0, y: pos.y ?? 0, w: size.width ?? 1920, h: size.height ?? 1080 };
  };

  const renderRectShape = (shape: RectShape, idx: number) => {
    const { x, y, w, h } = getShapePosition(shape);
    const bgColor = shape.fill_color || (isDark ? '#1E293B' : '#F8FAFC');
    const opacity = shape.transparency !== undefined ? Math.max(0.1, Math.min(1, 1 - shape.transparency)) : 0.95;
    const borderRadius = shape.shape_type === 'rounded_rect' || shape.shape_type === 'rounded_rectangle' ? '8px' : '0';
    return (
      <div
        key={`rect-${idx}`}
        className="absolute"
        style={{
          left: `${(x / PPT_CANVAS_WIDTH) * 100}%`, top: `${(y / PPT_CANVAS_HEIGHT) * 100}%`,
          width: `${(w / PPT_CANVAS_WIDTH) * 100}%`, height: `${(h / PPT_CANVAS_HEIGHT) * 100}%`,
          backgroundColor: bgColor, opacity, borderRadius,
          border: shape.line_color && shape.line_color !== 'null' ? `${shape.line_width || 1}px solid ${shape.line_color}` : 'none',
        }}
      >{shape.text && <div style={{ fontSize: shape.font_size || 12, padding: 4 }}>{shape.text}</div>}</div>
    );
  };

  const renderOvalShape = (shape: RectShape, idx: number) => {
    const { x, y, w, h } = getShapePosition(shape);
    const bgColor = shape.fill_color || 'rgba(6,182,212,0.15)';
    return (
      <div
        key={`oval-${idx}`}
        className="absolute"
        style={{
          left: `${(x / PPT_CANVAS_WIDTH) * 100}%`, top: `${(y / PPT_CANVAS_HEIGHT) * 100}%`,
          width: `${(w / PPT_CANVAS_WIDTH) * 100}%`, height: `${(h / PPT_CANVAS_HEIGHT) * 100}%`,
          backgroundColor: bgColor, borderRadius: '50%', opacity: shape.transparency !== undefined ? Math.max(0.1, Math.min(1, 1 - shape.transparency)) : 0.8,
        }}
      />
    );
  };

  const renderTextBoxFromShapes = (shape: TextBoxShape, idx: number) => {
    const { x, y, w, h } = getShapePosition(shape);
    // 优先使用 paragraphs，兼容 content 字段
    let textContent = '';
    if (shape.paragraphs && shape.paragraphs.length > 0) {
      textContent = shape.paragraphs.map(p => p.text).join('\n');
    } else if ('content' in shape && typeof shape.content === 'string') {
      textContent = shape.content;
    }
    const fontSize = shape.font_size || 14;
    const color = shape.color || (isDark ? '#E2E8F0' : '#374151');
    return (
      <div
        key={`txt-${idx}`}
        className="absolute"
        style={{
          left: `${(x / PPT_CANVAS_WIDTH) * 100}%`, top: `${(y / PPT_CANVAS_HEIGHT) * 100}%`,
          width: `${(w / PPT_CANVAS_WIDTH) * 100}%`, height: `${(h / PPT_CANVAS_HEIGHT) * 100}%`,
          fontSize: isThumbnail ? fontSize * 0.75 : fontSize, color,
          display: 'flex', alignItems: 'center', overflow: 'hidden',
        }}
      >
        <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.4 }}>{textContent}</div>
      </div>
    );
  };

  const renderBulletListFromShapes = (shape: BulletListShape, idx: number) => {
    const { x, y, w, h } = getShapePosition(shape);
    const items = shape.items || [];
    const fontSize = (shape as any).font_size || 14;
    const color = shape.color || (isDark ? '#E2E8F0' : '#374151');
    const bulletChar = shape.bullet_char || '•';
    return (
      <div
        key={`bl-${idx}`}
        className="absolute"
        style={{
          left: `${(x / PPT_CANVAS_WIDTH) * 100}%`, top: `${(y / PPT_CANVAS_HEIGHT) * 100}%`,
          width: `${(w / PPT_CANVAS_WIDTH) * 100}%`, height: `${(h / PPT_CANVAS_HEIGHT) * 100}%`,
          fontSize: isThumbnail ? fontSize * 0.75 : fontSize, color,
        }}
      >{items.map((item, i) => (
        <div key={i} className="flex items-start gap-1 mb-1" style={{ paddingLeft: `${(item.level || 0) * 20}px` }}>
          <span className="flex-shrink-0">{bulletChar}</span>
          <span>{item.text}</span>
        </div>
      ))}</div>
    );
  };

  const renderImagePlaceholderFromShapes = (shape: ImagePlaceholderShape, idx: number) => {
    const { x, y, w, h } = getShapePosition(shape);
    return (
      <div
        key={`img-${idx}`}
        className="absolute flex items-center justify-center"
        style={{
          left: `${(x / PPT_CANVAS_WIDTH) * 100}%`, top: `${(y / PPT_CANVAS_HEIGHT) * 100}%`,
          width: `${(w / PPT_CANVAS_WIDTH) * 100}%`, height: `${(h / PPT_CANVAS_HEIGHT) * 100}%`,
          backgroundColor: '#F1F5F9', border: '2px solid #CBD5E1', borderRadius: '4px',
        }}
      >
        <div className="text-center" style={{ fontSize: isThumbnail ? 10 : 14, color: '#64748B' }}>
          <div className="mb-1">🖼️</div><div>{shape.label || 'Image'}</div>
        </div>
      </div>
    );
  };

  const renderGenericShape = (shape: GenericShape, idx: number) => {
    const { x, y, w, h } = getShapePosition(shape);
    const bgColor = shape.fill_color || 'rgba(6,182,212,0.15)';
    return (
      <div
        key={`gen-${idx}`}
        className="absolute"
        style={{
          left: `${(x / PPT_CANVAS_WIDTH) * 100}%`, top: `${(y / PPT_CANVAS_HEIGHT) * 100}%`,
          width: `${(w / PPT_CANVAS_WIDTH) * 100}%`, height: `${(h / PPT_CANVAS_HEIGHT) * 100}%`,
          backgroundColor: bgColor,
        }}
      />
    );
  };

  // 辅助函数:检查 visual_elements 中是否已包含标题
  const hasTitleInVisualElements = (): boolean => {
    if (!slide.visual_elements || !Array.isArray(slide.visual_elements)) {
      return false;
    }
    const titleText = getTitle();
    if (!titleText) return false;
    
    // 检查是否有 text_box 类型的元素，且内容与标题相似
    return slide.visual_elements.some(element => 
      element.type === 'text_box' && 
      'content' in element && 
      typeof element.content === 'string' &&
      (element.content.includes(titleText) || titleText.includes(element.content))
    );
  };

  // 辅助函数:检查 visual_elements 中是否已包含副标题
  const hasSubtitleInVisualElements = (): boolean => {
    if (!slide.visual_elements || !Array.isArray(slide.visual_elements) || !slide.subtitle) {
      return false;
    }
    
    return slide.visual_elements.some(element => 
      element.type === 'text_box' && 
      'content' in element && 
      typeof element.content === 'string' &&
      (element.content.includes(slide.subtitle!) || slide.subtitle!.includes(element.content))
    );
  };

  // 辅助函数:检查 visual_elements 中是否已包含要点列表
  const hasBulletsInVisualElements = (): boolean => {
    if (!slide.visual_elements || !Array.isArray(slide.visual_elements)) {
      return false;
    }
    
    // 检查是否有 bullet_list 类型或包含所有bullets内容的text_box
    const hasBulletList = slide.visual_elements.some(element => element.type === 'bullet_list');
    if (hasBulletList) return true;
    
    // 检查是否有text_box包含了大部分bullets内容
    const bullets = getBullets();
    if (bullets.length === 0) return false;
    
    const textBoxes = slide.visual_elements.filter(e => e.type === 'text_box' && 'content' in e && typeof e.content === 'string');
    for (const textBox of textBoxes) {
      const content = (textBox as TextBox).content;
      const matchCount = bullets.filter(bullet => content.includes(bullet)).length;
      if (matchCount >= bullets.length * 0.5) { // 如果匹配超过50%的要点
        return true;
      }
    }
    return false;
  };

  // 新架构:渲染结构化视觉元素
  const renderVisualElements = () => {
    if (!slide.visual_elements || !Array.isArray(slide.visual_elements)) {
      return null;
    }

    // 调试：打印第一个元素的归一化结果
    console.log('📊 [PPT Preview] visual_elements:', slide.visual_elements.length, '个元素');
    if (slide.visual_elements[0]) {
      const firstNorm = normalizeElement(slide.visual_elements[0]);
      console.log('  📋 第一个元素归一化后:', JSON.stringify(firstNorm, null, 2).substring(0, 500));
    }

    return (
      <div className="absolute inset-0 pointer-events-none">
        {slide.visual_elements.map((element, idx) => {
          if (!element || !element.type) return null;

          try {
            // 先归一化元素结构（兼容扁平格式和嵌套格式）
            const normalized = normalizeElement(element);
            if (!normalized) return null;

            switch (normalized.type) {
              case 'background_block':
                return renderBackgroundBlock(normalized as BackgroundBlock, idx);
              case 'shape':
                return renderShape(normalized as Shape, idx);
              case 'text_box':
                return renderTextBox(normalized as TextBox, idx);
              case 'decorative_line':
                return renderDecorativeLine(normalized as DecorativeLine, idx);
              case 'image_placeholder':
                return renderImagePlaceholder(normalized as ImagePlaceholder, idx);
              case 'bullet_list':
                return renderBulletList(normalized as BulletList, idx);
              default:
                console.warn('⚠️ Unknown visual element type:', normalized.type);
                return null;
            }
          } catch (error) {
            console.error('❌ Error rendering visual element:', error, element);
            return null;
          }
        })}
      </div>
    );
  };

  // 渲染背景色块
  const renderBackgroundBlock = (element: any, idx: number) => {
    // 防御性检查：确保必要属性存在，缺失则使用默认值
    if (!element.x && element.x !== 0 || !element.y && element.y !== 0 || !element.width || !element.height) {
      console.warn('⚠️ BackgroundBlock missing required properties, using defaults:', element);
      return null;
    }
    
    // 使用扁平格式字段
    const x = element.x ?? 0;
    const y = element.y ?? 0;
    const width = element.width ?? 1920;
    const height = element.height ?? 1080;
    const backgroundColor = element.fill_color || (isDark ? '#1E293B' : '#F8FAFC');
    const opacity = element.transparency !== undefined ? Math.max(0.1, Math.min(1, 1 - element.transparency)) : 0.95;

    return (
      <div
        key={`bg-${idx}`}
        className="absolute"
        style={{
          left: `${(x / 1920) * 100}%`,
          top: `${(y / 1080) * 100}%`,
          width: `${(width / 1920) * 100}%`,
          height: `${(height / 1080) * 100}%`,
          backgroundColor,
          opacity,
          zIndex: element.layer === 'top' ? 10 : 0,
        }}
      />
    );
  };

  // 辅助函数：归一化元素（扁平格式直接返回，嵌套格式转换为扁平）
  const normalizeElement = (el: any) => {
    if (!el || !el.type) return null;
    
    // 如果已有 position/size/style，说明是旧格式，转换为扁平格式
    if (el.position && el.size && el.style) {
      return {
        ...el,
        x: el.position.x ?? 0,
        y: el.position.y ?? 0,
        width: el.size.width ?? 1920,
        height: el.size.height ?? 1080,
        fill_color: el.style.fill_color,
        line_color: el.style.line_color,
        line_width: el.style.line_width,
        transparency: el.style.transparency,
        font_size: el.style.font_size,
        font_weight: el.style.font_weight,
        color: el.style.color,
        alignment: el.style.alignment,
        border_color: el.style.border_color,
        border_width: el.style.border_width,
        bullet_char: el.style.bullet_char,
        layer: el.style.layer,
      };
    }
    
    // 扁平格式，直接返回
    return {
      ...el,
      x: el.x ?? 0,
      y: el.y ?? 0,
      width: el.width ?? 1920,
      height: el.height ?? 1080,
      fill_color: el.fill_color,
      line_color: el.line_color,
      line_width: el.line_width,
      transparency: el.transparency,
      font_size: el.font_size,
      font_weight: el.font_weight,
      color: el.color,
      alignment: el.alignment,
      border_color: el.border_color,
      border_width: el.border_width,
      bullet_char: el.bullet_char,
      layer: el.layer,
    };
  };

  // 渲染几何形状
  const renderShape = (element: any, idx: number) => {
    // 防御性检查：确保必要属性存在，缺失则使用默认值
    if (!element.x && element.x !== 0 || !element.y && element.y !== 0 || !element.width || !element.height) {
      console.warn('⚠️ Shape missing required properties, using defaults:', element);
      return null;
    }
    
    // 使用扁平格式字段
    const x = element.x ?? 0;
    const y = element.y ?? 0;
    const width = element.width ?? 1920;
    const height = element.height ?? 1080;
    const shape_type = element.shape_type || 'rectangle';
    // 使用默认值：半透明强调色形状
    const backgroundColor = element.fill_color || (isDark ? 'rgba(6,182,212,0.15)' : 'rgba(6,182,212,0.1)');
    const borderColor = element.line_color || (isDark ? '#06B6D4' : '#0EA5E9');
    const borderWidth = element.line_width ?? 1;
    const opacity = element.transparency !== undefined ? Math.max(0.1, Math.min(1, 1 - element.transparency)) : 0.8;

    // 根据形状类型设置 borderRadius
    let borderRadius = '0';
    if (shape_type === 'oval') {
      borderRadius = '50%';
    } else if (shape_type === 'triangle') {
      // 三角形需要用 CSS clip-path 实现，这里简化为矩形
      borderRadius = '0';
    }

    return (
      <div
        key={`shape-${idx}`}
        className="absolute"
        style={{
          left: `${(x / 1920) * 100}%`,
          top: `${(y / 1080) * 100}%`,
          width: `${(width / 1920) * 100}%`,
          height: `${(height / 1080) * 100}%`,
          backgroundColor,
          border: borderWidth > 0 ? `${borderWidth}px solid ${borderColor}` : 'none',
          borderRadius,
          opacity,
        }}
      />
    );
  };

  // 渲染文本框
  const renderTextBox = (element: any, idx: number) => {
    // 防御性检查：确保必要属性存在，缺失则使用默认值
    if (!element.x && element.x !== 0 || !element.y && element.y !== 0 || !element.width || !element.height) {
      console.warn('⚠️ TextBox missing required properties, using defaults:', element);
      return null;
    }
    
    // 使用扁平格式字段
    const x = element.x ?? 0;
    const y = element.y ?? 0;
    const width = element.width ?? 1920;
    const height = element.height ?? 1080;
    const content = element.content || '';
    // 使用默认值：14px灰色文字
    const fontSize = element.font_size ?? 14;
    const fontWeight = element.font_weight || 'normal';
    const color = element.color || (isDark ? '#E2E8F0' : '#374151');
    const textAlign = element.alignment || 'left';

    // 缩略图模式下缩小字体
    const adjustedFontSize = isThumbnail ? fontSize * 0.75 : fontSize;

    return (
      <div
        key={`text-${idx}`}
        className="absolute"
        style={{
          left: `${(x / 1920) * 100}%`,
          top: `${(y / 1080) * 100}%`,
          width: `${(width / 1920) * 100}%`,
          height: `${(height / 1080) * 100}%`,
          fontSize: `${adjustedFontSize}px`,
          fontWeight,
          color,
          textAlign,
          display: 'flex',
          alignItems: 'center',
          justifyContent: textAlign === 'center' ? 'center' : textAlign === 'right' ? 'flex-end' : 'flex-start',
          overflow: 'hidden',
        }}
      >
        <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.4 }}>
          {content}
        </div>
      </div>
    );
  };

  // 渲染装饰线
  const renderDecorativeLine = (element: any, idx: number) => {
    // 防御性检查：确保必要属性存在，缺失则使用默认值
    if (!element.start || !element.end) {
      console.warn('⚠️ DecorativeLine missing required properties, using defaults:', element);
      return null;
    }
    
    const { start, end } = element;
    // 使用默认值：强调色细线
    const color = element.color || (isDark ? '#06B6D4' : '#0EA5E9');
    const lineWidth = element.line_width ?? 2;

    // 计算线条的角度和长度
    const dx = end.x - start.x;
    const dy = end.y - start.y;
    const length = Math.sqrt(dx * dx + dy * dy);
    const angle = Math.atan2(dy, dx) * (180 / Math.PI);

    return (
      <div
        key={`line-${idx}`}
        className="absolute"
        style={{
          left: `${(Math.min(start.x, end.x) / 1920) * 100}%`,
          top: `${(Math.min(start.y, end.y) / 1080) * 100}%`,
          width: `${(length / 1920) * 100}%`,
          height: `${lineWidth}px`,
          backgroundColor: color,
          transformOrigin: 'left center',
          transform: `rotate(${angle}deg)`,
        }}
      />
    );
  };

  // 渲染图片占位符
  const renderImagePlaceholder = (element: any, idx: number) => {
    // 防御性检查：确保必要属性存在，缺失则使用默认值
    if (!element.x && element.x !== 0 || !element.y && element.y !== 0 || !element.width || !element.height) {
      console.warn('⚠️ ImagePlaceholder missing required properties, using defaults:', element);
      return null;
    }
    
    // 使用扁平格式字段
    const x = element.x ?? 0;
    const y = element.y ?? 0;
    const width = element.width ?? 1920;
    const height = element.height ?? 1080;
    const label = element.label || 'Image';
    // 使用默认值：浅灰边框
    const borderColor = element.border_color || (isDark ? '#475569' : '#CBD5E1');
    const borderWidth = element.border_width ?? 2;

    return (
      <div
        key={`img-${idx}`}
        className="absolute flex items-center justify-center"
        style={{
          left: `${(x / 1920) * 100}%`,
          top: `${(y / 1080) * 100}%`,
          width: `${(width / 1920) * 100}%`,
          height: `${(height / 1080) * 100}%`,
          backgroundColor: '#F1F5F9',
          border: `${borderWidth}px solid ${borderColor}`,
          borderRadius: '4px',
        }}
      >
        <div className="text-center" style={{ fontSize: isThumbnail ? '10px' : '14px', color: '#64748B' }}>
          <div className="mb-1">🖼️</div>
          <div>{label}</div>
        </div>
      </div>
    );
  };

  // 渲染项目符号列表
  const renderBulletList = (element: any, idx: number) => {
    // 防御性检查：确保必要属性存在，缺失则使用默认值
    if (!element.x && element.x !== 0 || !element.y && element.y !== 0 || !element.width || !element.height || !element.items) {
      console.warn('⚠️ BulletList missing required properties, using defaults:', element);
      return null;
    }
    
    // 使用扁平格式字段
    const x = element.x ?? 0;
    const y = element.y ?? 0;
    const width = element.width ?? 1920;
    const height = element.height ?? 1080;
    const items = element.items || [];
    // 使用默认值：14px灰色文字
    const fontSize = element.font_size ?? 14;
    const color = element.color || (isDark ? '#E2E8F0' : '#374151');
    const bulletChar = element.bullet_char || '•';

    const adjustedFontSize = isThumbnail ? fontSize * 0.75 : fontSize;

    return (
      <div
        key={`bullet-${idx}`}
        className="absolute"
        style={{
          left: `${(x / 1920) * 100}%`,
          top: `${(y / 1080) * 100}%`,
          width: `${(width / 1920) * 100}%`,
          height: `${(height / 1080) * 100}%`,
          fontSize: `${adjustedFontSize}px`,
          color,
          overflow: 'hidden',
        }}
      >
        {items.map((item: any, itemIdx: number) => (
          <div
            key={itemIdx}
            className="flex items-start gap-1 mb-1"
            style={{ paddingLeft: `${item.level * 20}px` }}
          >
            <span className="flex-shrink-0">{bulletChar}</span>
            <span style={{ lineHeight: 1.4 }}>{item.text}</span>
          </div>
        ))}
      </div>
    );
  };

  // 根据布局类型渲染不同的样式
  const renderSlideContent = () => {
    const layoutType = slide.layout_type?.toLowerCase() || "";
    const title = getTitle();
    const bullets = getBullets();

    // python-pptx 原生 shapes 格式（新架构，优先级最高）
    if (slide.shapes && Array.isArray(slide.shapes) && slide.shapes.length > 0) {
      const shouldShowTitle = !hasTitleInShapes();
      const shouldShowSubtitle = !hasSubtitleInShapes();
      const shouldShowBullets = !hasBulletsInShapes();
      
      return (
        <div className={`h-full relative ${paddingClass}`} style={{ backgroundColor: colors.surface }}>
          {/* 渲染 python-pptx 原生 shapes */}
          {renderShapes()}
          
          {/* 渲染标题（如果没有被 shapes 覆盖） */}
          {shouldShowTitle && (
            <div className="relative z-10">
              <h2 className={`${titleFontSize} font-bold mb-2 line-clamp-2`} style={{ color: colors.title }}>
                {title || "页面标题"}
              </h2>
              
              {shouldShowSubtitle && slide.subtitle && (
                <p className={`${baseFontSize} mb-2 line-clamp-1`} style={{ color: colors.secondary }}>{slide.subtitle}</p>
              )}
              
              {shouldShowBullets && bullets.length > 0 && (
                <div className={spacingClass}>
                  {bullets.slice(0, isThumbnail ? 6 : undefined).map((bullet, idx) => (
                    <div key={idx} className="flex items-start gap-2">
                      <div className="w-1 h-1 rounded-full mt-1.5 flex-shrink-0" style={{ backgroundColor: colors.accent }} />
                      <p className={`${baseFontSize} leading-tight line-clamp-3`} style={{ color: colors.body }}>
                        {bullet}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      );
    }

    // 旧架构：如果有结构化的 visual_elements，使用新架构渲染
    if (slide.visual_elements && Array.isArray(slide.visual_elements) && slide.visual_elements.length > 0) {
      const shouldShowTitle = !hasTitleInVisualElements();
      const shouldShowSubtitle = !hasSubtitleInVisualElements();
      const shouldShowBullets = !hasBulletsInVisualElements();
      
      return (
        <div className={`h-full relative ${paddingClass}`} style={{ backgroundColor: colors.surface }}>
          {/* 渲染结构化视觉元素 */}
          {renderVisualElements()}
          
          {/* 渲染标题（如果没有被 visual_elements 覆盖） */}
          {shouldShowTitle && (
            <div className="relative z-10">
              <h2 className={`${titleFontSize} font-bold mb-2 line-clamp-2`} style={{ color: colors.title }}>
                {title || "页面标题"}
              </h2>
              
              {shouldShowSubtitle && slide.subtitle && (
                <p className={`${baseFontSize} mb-2 line-clamp-1`} style={{ color: colors.secondary }}>{slide.subtitle}</p>
              )}
              
              {shouldShowBullets && bullets.length > 0 && (
                <div className={spacingClass}>
                  {bullets.slice(0, isThumbnail ? 6 : undefined).map((bullet, idx) => (
                    <div key={idx} className="flex items-start gap-2">
                      <div className="w-1 h-1 rounded-full mt-1.5 flex-shrink-0" style={{ backgroundColor: colors.accent }} />
                      <p className={`${baseFontSize} leading-tight line-clamp-3`} style={{ color: colors.body }}>
                        {bullet}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      );
    }

    // 旧架构：基于布局类型的传统渲染

    // 封面页
    if (layoutType.includes("封面") || slide.slide_number === 1) {
      return (
        <div className={`h-full flex flex-col items-center justify-center ${paddingClass}`} style={{ background: colors.backgroundGradient }}>
          <h1 className={`${headingFontSize} font-bold mb-2 text-center leading-tight`} style={{ color: colors.title }}>
            {title || "标题"}
          </h1>
          {slide.subtitle && (
            <p className={`${baseFontSize} text-center line-clamp-2`} style={{ color: colors.secondary }}>
              {slide.subtitle}
            </p>
          )}
          {bullets.length > 0 && (
            <div className={`mt-4 ${spacingClass}`}>
              {/* 缩略图模式最多显示4个要点,完整模式显示全部 */}
              {bullets.slice(0, isThumbnail ? 4 : undefined).map((bullet, idx) => (
                <div key={idx} className="flex items-center gap-1" style={{ color: colors.secondary }}>
                  <div className="w-1 h-1 rounded-full flex-shrink-0" style={{ backgroundColor: colors.accent }} />
                  <span className={`${baseFontSize} line-clamp-2`}>{bullet}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      );
    }

    // 目录页
    if (layoutType.includes("目录")) {
      return (
        <div className={`h-full ${paddingClass}`} style={{ backgroundColor: colors.surface }}>
          <h2 className={`${headingFontSize} font-bold mb-3 pb-1 border-b-2 line-clamp-1`} style={{ color: colors.title, borderColor: colors.accent }}>
            {title || "目录"}
          </h2>
          <div className={`grid grid-cols-2 gap-2`}>
            {/* 缩略图模式最多显示5个项目,完整模式显示全部 */}
            {bullets.slice(0, isThumbnail ? 5 : undefined).map((bullet, idx) => (
              <div key={idx} className="p-2 rounded border-l-2" style={{ backgroundColor: colors.surfaceAlt, borderColor: colors.accent }}>
                <div className={`${baseFontSize} mb-0.5`} style={{ color: colors.secondary }}>{idx + 1}.</div>
                <div className={`${baseFontSize} font-medium line-clamp-2`} style={{ color: colors.body }}>{bullet}</div>
              </div>
            ))}
          </div>
        </div>
      );
    }

    // 内容页(默认)
    return (
      <div className={`h-full ${paddingClass}`} style={{ backgroundColor: colors.surface }}>
        {/* 顶部彩色标题栏 */}
        <div className="h-1 w-full rounded mb-2" style={{ backgroundColor: colors.accent }} />
        
        <h2 className={`${titleFontSize} font-bold mb-2 line-clamp-2`} style={{ color: colors.title }}>
          {title || "页面标题"}
        </h2>
        
        {slide.subtitle && (
          <p className={`${baseFontSize} mb-2 line-clamp-1`} style={{ color: colors.secondary }}>{slide.subtitle}</p>
        )}
        
        {bullets.length > 0 && (
          <div className={spacingClass}>
            {/* 缩略图模式最多显示6个要点,完整模式显示全部 */}
            {bullets.slice(0, isThumbnail ? 6 : undefined).map((bullet, idx) => (
              <div key={idx} className="flex items-start gap-2">
                <div className="w-1 h-1 rounded-full mt-1.5 flex-shrink-0" style={{ backgroundColor: colors.accent }} />
                <p className={`${baseFontSize} leading-tight line-clamp-3`} style={{ color: colors.body }}>
                  {bullet}
                </p>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  };

  return (
    <div 
      onClick={onClick}
      className={`relative cursor-pointer transition-all duration-200 ${isActive ? "shadow-lg scale-105" : "hover:shadow-md hover:scale-102"}`}
      style={isActive ? { boxShadow: `0 0 0 2px ${colors.activeRing}, 0 12px 28px rgba(0, 0, 0, 0.18)` } : undefined}
    >
      {/* 幻灯片容器 - 16:9比例 */}
      <div className="aspect-video w-full overflow-hidden rounded-lg shadow-md bg-white">
        {renderSlideContent()}
      </div>
      
      {/* 页码标签 - 根据模式调整大小和位置 */}
      <div className={`absolute ${isThumbnail ? 'bottom-1 right-1' : '-bottom-2 -right-2'} ${isThumbnail ? 'text-[10px] px-2 py-0.5' : 'text-xs px-2.5 py-1'} rounded-full shadow-lg z-20 font-bold`} style={{ backgroundColor: colors.badge, color: colors.badgeText }}>
        {slide.slide_number}
      </div>
      
      {/* 激活指示器 - 仅在完整模式下显示 */}
      {!isThumbnail && isActive && (
        <div className="absolute -top-1 -left-1 w-3 h-3 rounded-full border-2 border-white shadow" style={{ backgroundColor: colors.activeDot }} />
      )}
    </div>
  );
});

export default PPTSlidePreview;
