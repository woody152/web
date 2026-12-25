import dtale
import os
import pandas as pd
import threading
import time
import tkinter as tk
import winreg

from tkinter import ttk, PhotoImage, messagebox
from typing import Dict, List

from gridtrading import GridTrading
from palmmicroapi import PalmmicroAPI, PalmmicroDataFrame
from palmmicrosocket import PalmmicroSocket
from palmmicrostock import PalmmicroWrapper, SinaStock, TdxStock, IbkrStock, PalmmicroStock
from telegrammsg import TelegramMsg

class PalmmicroApp:
	TIMEOUT = 4
	REG_PATH = r'Software\Palmmicro\auto'
	DEFAULT_TDX_PATH = 'C:/new_tdx64/PYPlugins/user'
	DEFAULT_TDX_BLOCK = 'PLMM'
	DEFAULT_GEOMETRY = '1024x768'
	# RenderMode: 0=不连接, 1=onrender公网, 2=腾讯云
	RENDER_URLS = {1: 'wss://palmmicro.onrender.com/ws',
				   2: 'ws://43.129.92.33:10000/ws',
				  }
	DEFAULT_RENDER_MODE = 0
	DEFAULT_TWS_PORT = 7497
	DEFAULT_TWS_ID = 2
	DEFAULT_TELEGRAM = False
	DEFAULT_DTALE = True
	DEFAULT_FUT_DICT = {'hf_CL': 'MCL202702',
						'hf_ES': 'MES202703',
						'hf_GC': '1OZ202702',
						'hf_NQ': 'MNQ202703'
					   }
	DEFAULT_MULTIPLIER = {'hf_CL': 100,
						  'hf_ES': 5,
						  'hf_GC': 1,
						  'hf_NQ': 2,
						  'hf_SI': 5000,
						  'nf_AG0': 15,
						  'nf_M0': 10,
						  'default': 1
						 }	

	def __init__(self, root):
		self.root = root
		root.title('Palmmicro')
		self.running = True
		# 软件版本号
		self.version = '版本0.92'
		self.strTdxPath = self._load_tdx_path()
		self.strTdxBlock = self._load_tdx_block()
		# 把DataFrame数据发送到公网, 未避免重复发送, 大家在运行前先看一下onrender.com和腾讯云上有没有数据在刷新。
		self.iRenderMode = self._load_render_mode()
		self.iTwsPort = self._load_tws_port()
		self.iTwsId = self._load_tws_id()
		self.bTelegram = self._load_telegram()
		self.bDtale = self._load_dtale()
		# 加载期货合约映射, 并注入到 PalmmicroWrapper.arFutureDict, 供后续 IbkrStock/PalmmicroWrapper 使用
		self.dFutDict = self._load_fut_dict()
		PalmmicroWrapper.arFutureDict = dict(self.dFutDict)
		# 加载期货倍率映射, 并注入到 PalmmicroAPI.arMultiplier
		self.dMultiplier = self._load_multiplier()
		PalmmicroAPI.arMultiplier = dict(self.dMultiplier)		
		# 创建DataFrame
		self.df = self.create_dataframe()
		if self.df is not None:
			# 启动数据更新线程
			self.update_thread = threading.Thread(target = self.update_data_loop, daemon = True, name = f'{self.__class__.__name__}-{self.version}')
			self.update_thread.start()
			if self.iRenderMode > 0:
				self.sender = PalmmicroSocket(self.RENDER_URLS[self.iRenderMode], self.get_current_data)
				self.sender.start()
			# 绑定窗口关闭事件
			root.protocol('WM_DELETE_WINDOW', self.on_closing)
		# 创建UI
		self.setup_ui()
		icon = PhotoImage(file = 'redfox.png')
		root.geometry(self._load_geometry())  # 恢复上次保存的窗口大小
		root.resizable(True, True)
		root.iconphoto(True, icon)
		# 保持引用, 防止被垃圾回收
		root.icon_image = icon

	# iRenderMode > 0的时候使用的回调函数 - 返回当前最新数据
	def get_current_data(self) -> pd.DataFrame | None:
		if (self.iRenderMode == 1 and PalmmicroStock.IsChinaMarketOpen()) or self.iRenderMode == 2:
			return self.pdf.GetDisplayDataFrame()
		return None

	def _debug(self, strDebug: str):
		self.strError = strDebug
		TdxStock.TqDebug(strDebug)

	def _waitIbkrStock(self, arIbkrStock, arIbkrSymbol):
		iCount = 0
		while True:
			self.arMktList = list(arIbkrStock.values())
			arSymbol = {d.GetSymbol() for d in self.arMktList}
			if set(arIbkrSymbol).issubset(arSymbol):
				return True
			iCount += 1
			if iCount > self.TIMEOUT:
				return False
			time.sleep(1)

	def _waitSinaStock(self):
		arFutureSymbol = SinaStock.GetFutureSymbols()
		iCount = 0
		bFilled = False
		while True:
			if all(key in self.arSinaStock for key in arFutureSymbol):
				bFilled = True
				break
			iCount += 1
			if iCount > self.TIMEOUT:
				break
			time.sleep(1)
		if bFilled:	
			for strSymbol in arFutureSymbol:
				self.arMktList.append(self.arSinaStock[strSymbol])
		return bFilled

	@staticmethod
	def _getIbkrSymbolArray(arMapping):
		arSymbol = list(set(s for sublist in arMapping.values() for s in sublist))
		for strSymbol in SinaStock.GetFutureSymbols():
			if strSymbol in arSymbol:
				arSymbol.remove(strSymbol)
		TdxStock.TqDebug(','.join(arSymbol))
		return arSymbol

	def create_dataframe(self):
		self.arMktList = []
		self.arTdxStock = TdxStock.TqInit(self.strTdxPath, self.strTdxBlock)
		if self.arTdxStock is None:
			self.strError = f'没有在"{self.strTdxPath}"找到通达信Python软件, 请点击"{self.version}"按钮检查路径, 安装运行支持Python接口的64位通达信程序。'
			return None
		else:
			if len(self.arTdxStock) == 0:
				self._debug(f'没有找到通达信自定义板块"{self.strTdxBlock}", 请先在自定义板块设置中导入Palmmicro.EBK文件。')
				return None
		self.arSinaStock = SinaStock.TaskInit()
		try:
			from _mytoken import BOT_TOKEN	# type: ignore
			config_dict = PalmmicroAPI.FetchData(PalmmicroStock.JoinSymbols(self.arTdxStock), BOT_TOKEN)
			if config_dict is None:
				self._debug('连接PalmmicroAPI接口失败, 请重新运行程序。多次失败的话可以尝试换一个网络和IP地址后再连接。')
				return None
			else:
				if not isinstance(config_dict, dict):
					self._debug('没有正确获得PalmmicroAPI接口数据, 原因是: ' + config_dict)
					return None
		except (ImportError, AttributeError):
			# 模块不存在或没有 BOT_TOKEN 变量
			self._debug('没有找到PalmmicroAPI接口密钥, 请联系woody@palmmicro.com获取授权。')
			return None
		self.grid = GridTrading(TdxStock.TqHasGrid())
		self.tg = TelegramMsg(self.bTelegram)
		api = PalmmicroAPI(config_dict)
		arIbkrSymbol = self._getIbkrSymbolArray(api.GetMapping())
		arIbkrStock = IbkrStock.InitAPI(arIbkrSymbol, self.grid.GetSymbolArray(), self.iTwsPort, self.iTwsId)
		if not self._waitIbkrStock(arIbkrStock, arIbkrSymbol):
			self._debug(f'没有找到TWS数据, 请确认TWS已经运行, 并且TWS API已经在{self.iTwsPort}端口打开了监听。')
			return None		
		if not self._waitSinaStock():
			self._debug('没有找到新浪数据, 请确认网络通信正常。')
			return None
		self.pdf = PalmmicroDataFrame(api)
		df = self.pdf.GetDataFrame()
		if self.bDtale:
			self.dtale_column_formats = {'Percent': {'fmt': '0.00%'}, 'SymbolPrice': {'fmt': '0.000'}}
			self.dtale = dtale.show(df, host = '127.0.0.1', port = 40005, column_formats = self.dtale_column_formats, reaper_on = False)
			self.dtale.open_browser()
		else:
			self.dtale = None
		return df

	# 点击版本号按钮：弹出连接模式选择对话框。
	def on_version_clicked(self):
		dialog = tk.Toplevel(self.root)
		dialog.title('系统设置')
		dialog.transient(self.root)
		dialog.grab_set()
		dialog.resizable(False, False)
		strTdxPathVar = tk.StringVar(value = self.strTdxPath)
		strTdxBlockVar = tk.StringVar(value = self.strTdxBlock)
		iVar = tk.IntVar(value = self.iRenderMode)
		# TWS 参数用字符串变量保存, 方便校验后再转 int
		strPortVar = tk.StringVar(value = str(self.iTwsPort))
		strIdVar = tk.StringVar(value = str(self.iTwsId))
		bTelegramVar = tk.BooleanVar(value = self.bTelegram)
		bDtaleVar = tk.BooleanVar(value = self.bDtale)
		frame = ttk.Frame(dialog, padding = 15)
		frame.pack(fill = tk.BOTH, expand = True)
		tdx_frame = ttk.LabelFrame(frame, text = '通达信', padding = 10)
		tdx_frame.pack(fill = tk.X, pady = (0, 0))
		ttk.Label(tdx_frame, text = 'Python接口安装路径:').grid(row = 0, column = 0, sticky = 'w', pady = 2)
		arHistory = self._load_tdx_path_history()
		if self.strTdxPath not in arHistory:
			arHistory.insert(0, self.strTdxPath)
		tdx_combo = ttk.Combobox(tdx_frame, textvariable = strTdxPathVar, values = arHistory[:5], width = 50)
		tdx_combo.grid(row = 0, column = 1, sticky = 'w', padx = (10, 0), pady = 2)		
		ttk.Label(tdx_frame, text = '自定义板块:').grid(row = 1, column = 0, sticky = 'w', pady = 2)
		ttk.Entry(tdx_frame, textvariable = strTdxBlockVar, width = 10).grid(row = 1, column = 1, sticky = 'w', padx = (10, 0), pady = 2)
		tws_frame = ttk.LabelFrame(frame, text = 'TWS API连接参数', padding = 10)
		tws_frame.pack(fill = tk.X, pady = (15, 0))
		ttk.Label(tws_frame, text = '端口:').grid(row = 0, column = 0, sticky = 'w', pady = 2)
		ttk.Entry(tws_frame, textvariable = strPortVar, width = 10).grid(row = 0, column = 1, sticky = 'w', padx = (10, 0), pady = 2)
		ttk.Label(tws_frame, text = '(默认 7497)').grid(row = 0, column = 2, sticky = 'w', padx = (10, 0), pady = 2)
		ttk.Label(tws_frame, text = 'Client ID:').grid(row = 1, column = 0, sticky = 'w', pady = 2)
		ttk.Entry(tws_frame, textvariable = strIdVar, width = 10).grid(row = 1, column = 1, sticky = 'w', padx = (10, 0), pady = 2)
		ttk.Label(tws_frame, text = '(默认 2)').grid(row = 1, column = 2, sticky = 'w', padx = (10, 0), pady = 2)
		dtale_frame = ttk.LabelFrame(frame, text = '本地网页', padding = 10)
		dtale_frame.pack(fill = tk.X, pady = (15, 0))
		ttk.Checkbutton(dtale_frame, text = '在浏览器打开D-Tale页面', variable = bDtaleVar, onvalue = True, offvalue = False).pack(anchor = 'w', pady = 2)
		render_frame = ttk.LabelFrame(frame, text = '汇总消息发送方式', padding = 10)
		render_frame.pack(fill = tk.X, pady = (15, 0))
		arOptions = [(0, '不发送(不连接任何服务器)'),
					 (1, 'palmmicro.onrender.com 公网服务器'),
					 (2, '腾讯云测试服务器'),
					]
		for iValue, strText in arOptions:
			ttk.Radiobutton(render_frame, text = strText, variable = iVar, value = iValue).pack(anchor = 'w', pady = 2)
		trade_frame = ttk.LabelFrame(frame, text = '单独消息发送方式', padding = 10)
		trade_frame.pack(fill = tk.X, pady = (15, 0))
		ttk.Checkbutton(trade_frame, text = '企业微信', variable = bTelegramVar, onvalue = True, offvalue = False).pack(anchor = 'w', pady = 2)
		adv_frame = ttk.Frame(frame)
		adv_frame.pack(fill = tk.X, pady = (15, 0))
		ttk.Button(adv_frame, text = '期货合约和倍率设置...', command = self._open_future_settings).pack(anchor = 'w')		
		ttk.Label(frame, text = '修改后需重启程序生效。', foreground = 'gray').pack(anchor = 'w', pady = (10, 0))

		def _on_ok():
			# 校验 TWS 端口
			try:
				iPort = int(strPortVar.get().strip())
				if iPort < 1 or iPort > 65535:
					raise ValueError
			except ValueError:
				messagebox.showerror('错误', '端口必须是 1 到 65535 之间的整数。', parent = dialog)
				return
			# 校验 Client ID
			try:
				iId = int(strIdVar.get().strip())
				if iId < 0:
					raise ValueError
			except ValueError:
				messagebox.showerror('错误', 'Client ID 必须是非负整数。', parent = dialog)
				return
			iNewMode = iVar.get()
			bTelegram = bTelegramVar.get()
			bDtale = bDtaleVar.get()
			strNewTdxPath = strTdxPathVar.get().strip()
			strNewTdxBlock = strTdxBlockVar.get().strip()
			if not strNewTdxPath:
				messagebox.showerror('错误', '通达信路径不能为空。', parent = dialog)
				return
			if not os.path.isdir(strNewTdxPath):
				if not messagebox.askyesno('提示', f'路径 "{strNewTdxPath}" 不存在, 仍要保存吗?', parent = dialog):
					return
			self._save_render_mode(iNewMode)
			self._save_tws_port(iPort)
			self._save_tws_id(iId)
			self._save_telegram(bTelegram)
			self._save_dtale(bDtale)
			self._save_tdx_path(strNewTdxPath)
			self._save_tdx_path_history(strNewTdxPath)
			self._save_tdx_block(strNewTdxBlock)
			dialog.destroy()
			bChanged = (self.iRenderMode != iNewMode) or (self.iTwsPort != iPort) or (self.iTwsId != iId) or (self.bTelegram != bTelegram) or (self.bDtale != bDtale) or (self.strTdxPath != strNewTdxPath) or (self.strTdxBlock != strNewTdxBlock)
			if bChanged:
				self.iRenderMode = iNewMode
				self.iTwsPort = iPort
				self.iTwsId = iId
				self.bTelegram = bTelegram
				self.bDtale = bDtale
				self.strTdxPath = strNewTdxPath
				self.strTdxBlock = strNewTdxBlock
				messagebox.showinfo('提示', '设置已保存, 重启程序后生效。', parent = self.root)							

		def _on_reset():
			if not messagebox.askyesno('确认', '确定要恢复缺省设置吗? 所有自定义配置将被清除。', parent = dialog):
				return
			self._reset_settings()
			dialog.destroy()
			# 重建对话框以刷新显示为缺省值
			self.on_version_clicked()
			messagebox.showinfo('提示', '已恢复缺省设置, 重启程序后生效。', parent = self.root)

		btn_frame = ttk.Frame(frame)
		btn_frame.pack(fill = tk.X, pady = (15, 0))
		ttk.Button(btn_frame, text = '恢复缺省设置', command = _on_reset).pack(side = tk.LEFT)
		ttk.Button(btn_frame, text = '确定', command = _on_ok).pack(side = tk.RIGHT)
		ttk.Button(btn_frame, text = '取消', command = dialog.destroy).pack(side = tk.RIGHT, padx = (0, 10))
		# 居中显示在父窗口上
		dialog.update_idletasks()
		iX = self.root.winfo_x() + (self.root.winfo_width() - dialog.winfo_width()) // 2
		iY = self.root.winfo_y() + (self.root.winfo_height() - dialog.winfo_height()) // 2
		dialog.geometry(f'+{iX}+{iY}')

	# 期货设置对话框: 左侧List列出DEFAULT_FUT_DICT中的期货, 选中后在右侧修改对应的IBKR合约和倍率;
	# 列表中4个期货使用编辑值, DEFAULT_MULTIPLIER中其余键一律回退到缺省数值。
	def _open_future_settings(self):
		dialog = tk.Toplevel(self.root)
		dialog.title('期货设置')
		dialog.transient(self.root)
		dialog.grab_set()
		dialog.resizable(False, False)
		frame = ttk.Frame(dialog, padding = 15)
		frame.pack(fill = tk.BOTH, expand = True, side = tk.TOP)
		# 以 DEFAULT_FUT_DICT 的 key 作为固定列表项, 顺序稳定
		arSymbols = list(self.DEFAULT_FUT_DICT.keys())
		# 当前编辑值(用副本, 取消时不污染 self)
		dFutDict = dict(self.dFutDict)
		# 倍率统一用字符串暂存原始输入, 确定时再转 int 校验
		dMulStr = {k: str(v) for k, v in self.dMultiplier.items()}
		# 左侧: 期货List
		left_frame = ttk.LabelFrame(frame, text = '新浪期货', padding = 10)
		left_frame.pack(side = tk.LEFT, fill = tk.Y)
		listbox = tk.Listbox(left_frame, height = 6, width = 14, exportselection = False)
		listbox.pack(fill = tk.Y)
		for strSymbol in arSymbols:
			listbox.insert(tk.END, strSymbol)
		# 右侧: 编辑区
		right_frame = ttk.LabelFrame(frame, text = '对应设置', padding = 10)
		right_frame.pack(side = tk.LEFT, fill = tk.BOTH, expand = True, padx = (15, 0))
		strFutVar = tk.StringVar()
		strMulVar = tk.StringVar()
		ttk.Label(right_frame, text = 'IBKR合约:').grid(row = 0, column = 0, sticky = 'w', pady = 2)
		fut_entry = ttk.Entry(right_frame, textvariable = strFutVar, width = 24)
		fut_entry.grid(row = 0, column = 1, sticky = 'w', padx = (10, 0), pady = 2)
		ttk.Label(right_frame, text = '(如 1OZ202702)').grid(row = 0, column = 2, sticky = 'w', padx = (10, 0), pady = 2)
		ttk.Label(right_frame, text = '倍率:').grid(row = 1, column = 0, sticky = 'w', pady = 2)
		mul_entry = ttk.Entry(right_frame, textvariable = strMulVar, width = 10)
		mul_entry.grid(row = 1, column = 1, sticky = 'w', padx = (10, 0), pady = 2)
		ttk.Label(right_frame, text = '(正整数)').grid(row = 1, column = 2, sticky = 'w', padx = (10, 0), pady = 2)
		# 当前选中的符号
		strCurrent = [None]

		# 把右侧编辑框的当前值先写回字典, 再加载新选中项
		def _flush_current():
			strSymbol = strCurrent[0]
			if strSymbol is None:
				return
			dFutDict[strSymbol] = strFutVar.get().strip()
			dMulStr[strSymbol] = strMulVar.get().strip()

		# 选中某一项: 先把上一项写回, 再加载新项
		def _on_select(evt = None):
			arSel = listbox.curselection()
			if not arSel:
				return
			_flush_current()
			strSymbol = arSymbols[arSel[0]]
			strCurrent[0] = strSymbol
			strFutVar.set(dFutDict.get(strSymbol, ''))
			strMulVar.set(dMulStr.get(strSymbol, ''))
			fut_entry.focus_set()
			fut_entry.selection_range(0, tk.END)

		listbox.bind('<<ListboxSelect>>', _on_select)
		# 默认选中第一项
		listbox.selection_set(0)
		_on_select()

		def _on_ok():
			# 先把当前编辑框内容写回
			_flush_current()
			# 校验: 每个期货都必须有合法合约和正整数倍率
			dNewMultiplier = {}
			for strSymbol in arSymbols:
				strFut = dFutDict.get(strSymbol, '').strip()
				if not strFut:
					messagebox.showerror('错误', f'{strSymbol} 的IBKR合约不能为空。', parent = dialog)
					return
				if PalmmicroWrapper.MatchFutureSymbol(strFut) is None:
					messagebox.showerror('错误', f'{strSymbol} 的IBKR合约代码形态不正确: "{strFut}", 应为 字母+6位数字(如 MCL202702) 或 数字+字母+6位数字(如 1OZ202702)。', parent = dialog)
					return
				strMul = dMulStr.get(strSymbol, '').strip()
				try:
					iVal = int(strMul)
				except ValueError:
					messagebox.showerror('错误', f'{strSymbol} 的倍率必须是整数: "{strMul}"。', parent = dialog)
					return
				if iVal <= 0:
					messagebox.showerror('错误', f'{strSymbol} 的倍率必须为正整数: "{strMul}"。', parent = dialog)
					return
				dNewMultiplier[strSymbol] = iVal
			# 列表中的4个期货用编辑值, 其余键一律回退到 DEFAULT_MULTIPLIER 的缺省数值
			dNewFutDict = {strSymbol: dFutDict[strSymbol] for strSymbol in arSymbols}
			for strKey, iVal in self.DEFAULT_MULTIPLIER.items():
				if strKey not in dNewMultiplier:
					dNewMultiplier[strKey] = iVal
			# 安全兜底: 确保 default 一定存在
			dNewMultiplier.setdefault('default', 1)
			self._save_fut_dict(dNewFutDict)
			self._save_multiplier(dNewMultiplier)
			dialog.destroy()
			bChanged = (self.dFutDict != dNewFutDict) or (self.dMultiplier != dNewMultiplier)
			if bChanged:
				self.dFutDict = dNewFutDict
				self.dMultiplier = dNewMultiplier
				messagebox.showinfo('提示', '期货设置已保存, 重启程序后生效。', parent = self.root)

		# 按钮固定放在对话框底部
		btn_frame = ttk.Frame(dialog, padding = (15, 0, 15, 15))
		btn_frame.pack(fill = tk.X, side = tk.BOTTOM)
		ttk.Button(btn_frame, text = '确定', command = _on_ok).pack(side = tk.RIGHT)
		ttk.Button(btn_frame, text = '取消', command = dialog.destroy).pack(side = tk.RIGHT, padx = (0, 10))
		# 居中显示在父窗口上
		dialog.update_idletasks()
		iX = self.root.winfo_x() + (self.root.winfo_width() - dialog.winfo_width()) // 2
		iY = self.root.winfo_y() + (self.root.winfo_height() - dialog.winfo_height()) // 2
		dialog.geometry(f'+{iX}+{iY}')

	# 设置UI界面
	def setup_ui(self):
		# 主框架
		main_frame = ttk.Frame(self.root, padding = '10')
		main_frame.pack(fill = tk.BOTH, expand = True)
		# 标题和版本号
		header_frame = ttk.Frame(main_frame)
		header_frame.pack(fill = tk.X, pady = (0, 10))
		title_label = ttk.Label(header_frame, text = '企业微信消息本地化部署软件', font = ('Arial', 12, 'bold'))
		title_label.pack(side = tk.LEFT)
		self.version_button = ttk.Button(header_frame, text = self.version, command = self.on_version_clicked)
		self.version_button.pack(side = tk.RIGHT)		
		# 先创建状态栏(在Treeview之前)
		strStatus = self.strError if self.df is None else '请在通达信TQ策略管理器中查看更多状态信息'
		self.status_label = ttk.Label(main_frame, text = strStatus, relief = tk.SUNKEN, anchor = tk.W)
		self.status_label.pack(fill = tk.X, pady = (10, 0), side = tk.BOTTOM)
		# 创建Treeview来显示DataFrame
		if self.df is not None:
			self.create_treeview(main_frame)
	
	# 创建Treeview显示DataFrame(带三重索引, 显示方式与print一致)
	def create_treeview(self, parent):
		# 创建容器
		tree_frame = ttk.Frame(parent)
		tree_frame.pack(fill = tk.BOTH, expand = True)
		# 添加滚动条
		v_scrollbar = ttk.Scrollbar(tree_frame, orient = tk.VERTICAL)
		h_scrollbar = ttk.Scrollbar(tree_frame, orient = tk.HORIZONTAL)
		# 定义列 - 与print(DataFrame)一致, 不重复显示索引
		# 索引列只显示一次：Symbol, Hedge, Type 作为前3列
		#columns = ['Symbol', 'Hedge', 'Type', 'Time', 'Percent', 'SymbolSize', 'SymbolPrice', 'HedgeSize', 'HedgePrice', 'Note']
		df_reset = self.df.reset_index()	# type: ignore
		columns = df_reset.columns.to_list()
		# 列显示名称
		#display_names = ['代码', '对冲代码', '方向', '时间', '溢价', '数量', '价格', '对冲数量', '对冲价格', '补充内容']
		display_df = self.pdf.GetDisplayDataFrame()
		display_names = display_df.columns.to_list()
		display_names.remove('折价')
		# 列宽度设置
		col_widths = [70, 74, 36, 60, 60, 80, 80, 80, 80, 300]
		# 创建Treeview
		self.tree = ttk.Treeview(tree_frame, columns = columns, show = 'headings', yscrollcommand = v_scrollbar.set, xscrollcommand = h_scrollbar.set, height = 15)
		# 配置滚动条
		v_scrollbar.config(command = self.tree.yview)
		h_scrollbar.config(command = self.tree.xview)
		# 设置列标题和宽度, 所有列左对齐
		for col, name, width in zip(columns, display_names, col_widths):
			self.tree.heading(col, text = name, anchor = 'w')
			self.tree.column(col, width = width, anchor = 'w', stretch = False)
		# 布局
		self.tree.grid(row = 0, column = 0, sticky = 'nsew')
		v_scrollbar.grid(row = 0, column = 1, sticky = 'ns')
		h_scrollbar.grid(row = 1, column = 0, sticky = 'ew')
		tree_frame.grid_rowconfigure(0, weight = 1)
		tree_frame.grid_columnconfigure(0, weight = 1)
		# 初始化显示数据
		self.refresh_treeview()
	
	# 刷新Treeview显示(保留三重索引, 与print一致)
	def refresh_treeview(self):
		# 清空现有数据
		for item in self.tree.get_children():
			self.tree.delete(item)
		filtered_df = self.pdf.GetDisplayDataFrame()
		for row_num, (index, row) in enumerate(filtered_df.iterrows()):			
			item_id = self.tree.insert('', tk.END, values = (row.iloc[0], row.iloc[1], row.iloc[2], row.iloc[3], row.iloc[4], row.iloc[6], row.iloc[7], row.iloc[8], row.iloc[9], row.iloc[10]))
			# 如果Percent为负数, 设置该行为红色
			if row.iloc[5]:
				self.tree.tag_configure('red', foreground = 'red')
				self.tree.item(item_id, tags = ('red',))
		# 更新状态
		if hasattr(self, 'status_label'):
			filtered_count = len(filtered_df)
			total_count = len(self.df)	# type: ignore
			self.status_label.config(text = f'显示行数: {filtered_count} (共{total_count}行, 过滤{total_count - filtered_count}行)')
	
	# 数据更新循环 - 每0.1秒更新一次
	def update_data_loop(self):
		while self.running:
			self.grid.Run()
			if self.update_data():
				# 在主线程中刷新UI
				self.root.after(0, self.refresh_treeview)
				if self.dtale is not None:
					self.dtale.data = self.pdf.GetDataFrame()
					self.dtale.update_settings(column_formats = self.dtale_column_formats)
			IbkrStock.ClearQueues()	# 所有订单状态处理完成, 清理掉本程序外下的订单带来的消息。
			time.sleep(0.1)

	def update_data(self):
		with PalmmicroStock._global_lock:
			bChanged = False
			for stock in self.arTdxStock.values():	# type: ignore
				for strType in stock.GetTypeList():
					strMktType = stock.GetPeerType(strType)
					for mkt_stock in self.arMktList:
						if stock.IsUpdated(strType) or mkt_stock.IsUpdated(strMktType):
							if self.pdf.ProcessPriceAndSize(stock, mkt_stock, strType, self.arSinaStock.get('CNY'), self.arMktList):
								bChanged = True
								if self.tg.IsRunning() and PalmmicroStock.IsChinaMarketOpen():
								#if self.tg.IsRunning():
									self.tg.UpdateData(self.pdf, stock, mkt_stock, strType, strMktType)
					stock.SetUpdated(strType, False)
			for strMktType in PalmmicroStock.GetTypeList():
				for mkt_stock in self.arMktList:
					mkt_stock.SetUpdated(strMktType, False)
			return bChanged
	
	# 窗口关闭时的回调函数 - 释放资源
	def on_closing(self):
		TdxStock.TqDebug('正在关闭PalmmicroApp...')
		self._save_geometry()	# 保存窗口大小
		# 停止更新线程
		self.running = False
		if self.update_thread.is_alive():
			self.update_thread.join(timeout = 1)
		# 释放资源
		self.cleanup_resources()
		# 关闭窗口
		self.root.destroy()
	
	def cleanup_resources(self):
		# 在这里可以添加需要释放的资源例如：关闭数据库连接、保存配置文件、释放大对象等
		TdxStock.TqDebug('释放资源...')
		if hasattr(self, 'sender'):
			self.sender.stop()
		IbkrStock.FreeAPI()
		SinaStock.TaskFree()
		#TdxStock.TqFree()
		print('不调用TqFree')
		# 清理DataFrame
		if hasattr(self, 'df'):
			del self.df
		# 清理Treeview
		if hasattr(self, 'tree'):
			for item in self.tree.get_children():
				self.tree.delete(item)

	@staticmethod
	def _debugSaveRegError(e, strItem):
		TdxStock.TqDebug(f'保存{strItem}失败: {e}')
	
	def _load_str(self, strKey: str, strDefault: str = '') -> str:
		try:
			with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				strVal, _ = winreg.QueryValueEx(key, strKey)
				if isinstance(strVal, str) and strVal.strip():
					return strVal
		except (FileNotFoundError, OSError, ValueError):
			...
		return strDefault

	def _save_str(self, strKey: str, strVal: str, strError: str):
		try:
			with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				winreg.SetValueEx(key, strKey, 0, winreg.REG_SZ, strVal)
		except OSError as e:
			self._debugSaveRegError(e, strError)

	def _load_int(self, strKey: str, iDefault: int = 1, iMax: int = 65535, iMin: int = 1) -> int:
		try:
			with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				strVal, _ = winreg.QueryValueEx(key, strKey)
				iVal = int(strVal)
				if iMin <= iVal <= iMax:
					return iVal
		except (FileNotFoundError, OSError, ValueError):
			...
		return iDefault

	def _save_int(self, strKey: str, iVal: int, strError: str):
		try:
			with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				winreg.SetValueEx(key, strKey, 0, winreg.REG_DWORD, iVal)
		except OSError as e:
			self._debugSaveRegError(e, strError)

	def _load_bool(self, strKey: str, bDefault: bool) -> bool:
		return bool(self._load_int(strKey, int(bDefault), 1, 0))

	def _save_bool(self, strKey: str, bValue: bool, strError: str):
		self._save_int(strKey, int(bValue), strError)

	# 从注册表读取窗口大小, 失败或没有记录时返回默认值。
	def _load_geometry(self) -> str:
		strGeometry = self._load_str('Geometry', self.DEFAULT_GEOMETRY)
		# 简单校验格式, 防止脏数据导致 geometry 报错
		iW, iH = strGeometry.lower().split('x')
		if int(iW) > 100 and int(iH) > 100:
			return strGeometry
		return self.DEFAULT_GEOMETRY

	# 把当前窗口大小写入注册表
	def _save_geometry(self):
		strGeometry = self.root.geometry()          # 形如 '1024x768+100+100'
		strSize = strGeometry.split('+')[0]         # 只保留 '1024x768'
		self._save_str('Geometry', strSize, '窗口大小')

	def _load_tdx_path(self) -> str:
		return self._load_str('TdxPath', self.DEFAULT_TDX_PATH)

	def _save_tdx_path(self, strPath: str):
		self._save_str('TdxPath', strPath, '通达信路径')

	def _load_tdx_path_history(self) -> List[str]:
		strHistory = self._load_str('TdxPathHistory')
		if strHistory != '':
			arHistory = [s for s in strHistory.split('|') if s.strip()]
			return arHistory[:5]
		return []

	def _save_tdx_path_history(self, strPath: str):
		# 把新路径放到最前面, 去重, 最多保留5个
		arHistory = [s for s in self._load_tdx_path_history() if s != strPath]
		arHistory.insert(0, strPath)
		arHistory = arHistory[:5]
		self._save_str('TdxPathHistory', '|'.join(arHistory), '通达信路径历史')

	def _load_tdx_block(self) -> str:
		return self._load_str('TdxBlock', self.DEFAULT_TDX_BLOCK)

	def _save_tdx_block(self, strBlock: str):
		self._save_str('TdxBlock', strBlock, '通达信自定义板块')

	def _load_render_mode(self) -> int:
		return self._load_int('RenderMode', self.DEFAULT_RENDER_MODE, 2, 0)		# if iMode in (0, 1, 2):

	def _save_render_mode(self, iMode: int):
		self._save_int('RenderMode', iMode, '汇总消息发送方式')

	def _load_tws_port(self) -> int:
		return self._load_int('TwsPort', self.DEFAULT_TWS_PORT)

	def _save_tws_port(self, iPort: int):
		self._save_int('TwsPort', iPort, 'TWS端口')

	def _load_tws_id(self) -> int:
		return self._load_int('TwsId', self.DEFAULT_TWS_ID, iMin = 0)

	def _save_tws_id(self, iId: int):
		self._save_int('TwsId', iId, 'TWS Client ID')

	def _load_telegram(self) -> bool:
		return self._load_bool('Telegram', self.DEFAULT_TELEGRAM)

	def _save_telegram(self, bValue: bool):
		self._save_bool('Telegram', bValue, '单独消息发送方式')

	def _load_dtale(self) -> bool:
		return self._load_bool('Dtale', self.DEFAULT_DTALE)

	def _save_dtale(self, bValue: bool):
		self._save_bool('Dtale', bValue, '本地网页')

	def _load_fut_dict(self) -> Dict[str, str]:
		# 从注册表读取 'hf_CL=MCL202702;hf_ES=MES202703' 格式的字符串
		try:
			with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				strValue, _ = winreg.QueryValueEx(key, 'FutDict')
				if isinstance(strValue, str) and strValue.strip():
					dResult = {}
					for strItem in strValue.split(';'):
						if '=' in strItem:
							strKey, strVal = strItem.split('=', 1)
							strKey = strKey.strip()
							strVal = strVal.strip()
							if strKey and strVal:
								dResult[strKey] = strVal
					if dResult:
						return dResult
		except (FileNotFoundError, OSError, ValueError):
			...
		return dict(self.DEFAULT_FUT_DICT)

	def _save_fut_dict(self, dFutDict: Dict[str, str]):
		strValue = ';'.join(f'{k}={v}' for k, v in dFutDict.items())
		try:
			with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				winreg.SetValueEx(key, 'FutDict', 0, winreg.REG_SZ, strValue)
		except OSError as e:
			self._debugSaveRegError(e, '期货合约映射')

	def _load_multiplier(self) -> Dict[str, int]:
		# 从注册表读取 'hf_CL=100;hf_ES=5;default=1' 格式的字符串
		try:
			with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				strValue, _ = winreg.QueryValueEx(key, 'Multiplier')
				if isinstance(strValue, str) and strValue.strip():
					dResult = {}
					for strItem in strValue.split(';'):
						if '=' in strItem:
							strKey, strVal = strItem.split('=', 1)
							strKey = strKey.strip()
							strVal = strVal.strip()
							if strKey and strVal:
								try:
									dResult[strKey] = int(strVal)
								except ValueError:
									continue
					if dResult:
						return dResult
		except (FileNotFoundError, OSError, ValueError):
			...
		return dict(self.DEFAULT_MULTIPLIER)

	def _save_multiplier(self, dMultiplier: Dict[str, int]):
		strValue = ';'.join(f'{k}={v}' for k, v in dMultiplier.items())
		try:
			with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				winreg.SetValueEx(key, 'Multiplier', 0, winreg.REG_SZ, strValue)
		except OSError as e:
			self._debugSaveRegError(e, '期货倍率映射')

	# 恢复缺省设置: 删除注册表中 Palmmicro 配置键, 让所有 _load_* 回退到 DEFAULT_*
	def _reset_settings(self):
		try:
			winreg.DeleteKey(winreg.HKEY_CURRENT_USER, self.REG_PATH)
		except FileNotFoundError:
			...	# 键本来就不存在, 无需处理
		except OSError as e:
			self._debugSaveRegError(e, '清除注册表配置')
		# 同步内存中的配置为缺省值
		self.strTdxPath = self.DEFAULT_TDX_PATH
		self.strTdxBlock = self.DEFAULT_TDX_BLOCK
		self.iRenderMode = self.DEFAULT_RENDER_MODE
		self.iTwsPort = self.DEFAULT_TWS_PORT
		self.iTwsId = self.DEFAULT_TWS_ID
		self.bTelegram = self.DEFAULT_TELEGRAM
		self.bDtale = self.DEFAULT_DTALE
		self.dFutDict = dict(self.DEFAULT_FUT_DICT)
		self.dMultiplier = dict(self.DEFAULT_MULTIPLIER)
