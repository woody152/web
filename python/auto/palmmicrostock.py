import json
import logging
import os
import pandas as pd
import queue
import re
import requests
import sched
import sys
import time
import threading

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from ibapi.contract import Contract
from ibapi.client import EClient
from ibapi.execution import Execution
from ibapi.order import Order
from ibapi.order_state import OrderState
from ibapi.wrapper import EWrapper

from typing import Any, Callable, Dict, List, Optional


#单个定时任务类, 封装任务及其调度信息
class PalmmicroTask:
	def __init__(self, name: str, func: Callable, interval: int, args: tuple = (), kwargs: Optional[Dict[str, Any]] = None, daemon: bool = True):
		self.name = name
		self.func = func
		self.interval = interval
		self.args = args
		self.kwargs = kwargs or {}
		self.daemon = daemon
		self.scheduler = sched.scheduler(time.time, time.sleep)
		self.thread: Optional[threading.Thread] = None
		self.is_running = False
		self.lock = threading.Lock()
		self.event_id: Optional[Any] = None
	
	def _execute_and_reschedule(self):
		#执行任务并重新调度自己
		try:
			self.func(*self.args, **self.kwargs)
		except Exception as e:
			print(f"任务 '{self.name}' 执行失败: {e}")
		finally:
			# 重新调度自己(如果任务仍在运行)
			with self.lock:
				if self.is_running:
					self.event_id = self.scheduler.enter(self.interval, 1, self._execute_and_reschedule)
	
	def _run_scheduler(self):
		#运行调度器循环
		while self.is_running:
			try:
				self.scheduler.run()
				# 当所有事件都执行完时, run()会返回, 需要短暂休眠避免CPU空转
				if self.is_running and not self.scheduler.queue:
					time.sleep(0.1)
			except Exception as e:
				print(f"任务 '{self.name}' 调度器异常: {e}")
				break
	
	def start(self, delay: int = 0):
		#启动定时任务
		with self.lock:
			if self.is_running:
				print(f"任务 '{self.name}' 已经在运行中")
				return
			self.is_running = True
			# 首次调度, 延迟delay秒后执行
			self.event_id = self.scheduler.enter(delay, 1, self._execute_and_reschedule)
			# 启动调度器线程
			self.thread = threading.Thread(target = self._run_scheduler, daemon = self.daemon, name = f'{self.__class__.__name__}-{self.name}')
			self.thread.start()
			#print(f"任务 '{self.name}' 已启动, 首次执行延迟 {delay} 秒")
	
	def stop(self, wait: bool = False):
		#停止定时任务
		with self.lock:
			if not self.is_running:
				print(f"任务 '{self.name}' 未在运行")
				return
			self.is_running = False
			# 从调度器队列中移除待执行的事件
			if self.event_id is not None:
				try:
					self.scheduler.cancel(self.event_id)
				except ValueError:
					...  # 事件可能已经执行了
			print(f"任务 '{self.name}' 已停止")
		if wait and self.thread and self.thread.is_alive():
			self.thread.join(timeout = 5)
	
	def is_alive(self) -> bool:
		#检查任务是否在运行
		if self.thread is None:
			return False
		return self.is_running and self.thread.is_alive()
	
	@staticmethod
	def GetThreadsDataFrame() -> pd.DataFrame:
		#获取线程信息并包含栈帧信息(需要 sys._current_frames())
		threads = threading.enumerate()
		current_thread = threading.current_thread()
		main_thread = threading.main_thread()
		# 获取所有线程的栈帧
		frames = sys._current_frames()
		thread_data: Dict[str, Any] = {'name': [], 'ident': [], 'alive': [], 'daemon': [], 'main': [], 'current': [], 'filename': [], 'line': [], 'function': []}
		for t in threads:
			thread_data['name'].append(t.name)
			thread_data['ident'].append(t.ident)
			thread_data['alive'].append(t.is_alive())
			thread_data['daemon'].append(t.daemon)
			thread_data['main'].append(t is main_thread)
			thread_data['current'].append(t is current_thread)
			# 获取栈帧信息
			if t.ident in frames:
				frame = frames[t.ident]
				thread_data['filename'].append(os.path.basename(frame.f_code.co_filename))
				thread_data['line'].append(frame.f_lineno)
				thread_data['function'].append(frame.f_code.co_name)
			else:
				thread_data['filename'].append(None)
				thread_data['line'].append(None)
				thread_data['function'].append(None)
		return pd.DataFrame(thread_data)


class PalmmicroStock:
	_global_lock = threading.Lock()

	def __init__(self, strSymbol: str, strName = None):
		self._data = {'symbol': strSymbol,
					  'LAST_price': None,
					  'VWAP_price': None,
					  'BUY_price': None,
					  'SELL_price': None,
					  'LAST_size': 1,
					  'BUY_size': None,
					  'SELL_size': None,
					  'LAST_updated': False,
					  'BUY_updated': False,
					  'SELL_updated': False
					 }
		if strName is None:
			self.strName = strSymbol
		else:
			self.strName = strName
	
	def set_value(self, key, value):
		self._data[key] = value
	
	def get_value(self, key):
		return self._data.get(key)
	
	def get_all_data(self):
		return self._data.copy()
	
	def update_data(self, new_data):
		if isinstance(new_data, dict):
			self._data.update(new_data)
	
	def delete_key(self, key):
		if key in self._data:
			del self._data[key]
			return True
		return False
	
	def clear_data(self):
		self._data.clear()

	def GetName(self) -> str:
		return self.strName

	def GetSymbol(self) -> str:
		strSymbol = self.get_value('symbol')
		if isinstance(strSymbol, str):
			return strSymbol
		return 'errorsymbol'

	def GetSymbolPrice(self, strType: str = 'LAST') -> Dict[str, float]:
		strSymbol = self.GetSymbol()
		fPrice = self.get_value(strType + '_price')
		if isinstance(fPrice, float):
			return {strSymbol: fPrice}
		return {strSymbol: 0.0}
	
	def GetSymbolSize(self, strType: str) -> Dict[str, int]:
		strSymbol = self.GetSymbol()
		iSize = self.get_value(strType + '_size')
		if isinstance(iSize, int):
			return {strSymbol: iSize}
		return {strSymbol: 0}
	
	def HasData(self, strType: str) -> bool:
		return self.get_value(strType + '_price') is not None and self.get_value(strType + '_size') is not None

	def IsUpdated(self, strType: str):
		if self.HasData(strType):
			return self.get_value(strType + '_updated')
		return False

	def SetUpdated(self, strType: str, bStatus: bool = True):
		#if strType in self.GetTypeList():
		if strType != 'VWAP':
			self.set_value(strType + '_updated', bStatus)
		
	def SetPrice(self, fPrice: float, strType: str = 'LAST') -> None:
		with PalmmicroStock._global_lock:
			fOld = self.get_value(strType + '_price')
			if fOld is None or abs(fOld - fPrice) > 0.0001:
				self.set_value(strType + '_price', fPrice)
				self.SetUpdated(strType)
			
	def SetSize(self, iSize: int, strType: str) -> None:
		with PalmmicroStock._global_lock:
			iOld = self.get_value(strType + '_size')
			if iOld is None or iOld != iSize:
				self.set_value(strType + '_size', iSize)
				self.SetUpdated(strType)

	@staticmethod
	def GetTypeList() -> List[str]:
		return ['BUY', 'SELL']

	@staticmethod
	def GetTypeDisplay(strType: str) -> str:
		if strType == 'SELL':
			return '卖出'
		return '买入'

	@staticmethod
	def GetPeerType(strType: str) -> str:
		if strType == 'SELL':
			return 'BUY'
		return 'SELL'

	@staticmethod
	def IsLOF(strSymbol: str) -> bool:
		return strSymbol.startswith(("SZ16", "SH50"))
	
	@staticmethod
	def IsSymbolA(strSymbol: str) -> bool:
		pattern = r'^(SH|SZ|BJ)\d{6}$'
		if re.match(pattern, strSymbol):
			return True
		return False

	@staticmethod
	def IsFutureSymbol(strSymbol: str) -> bool:
		if strSymbol.startswith('hf_'):
			return True
		return False

	@staticmethod
	def ConvertYahooNetValueSymbol(strSymbol: str) -> str:
		# 匹配 ^XXX-YY 格式, 并提取 XXX 部分
		pattern = r'^\^([A-Z]+)-[A-Z]{2}$'
		match = re.match(pattern, strSymbol)
		if match:
			return match.group(1)  # 返回符号主体部分
		else:
			return strSymbol  # 不符合格式则返回原字符串

	@staticmethod
	def JoinSymbols(arStock):
		return ','.join(arStock.keys())

	@staticmethod
	def GetExchangeTime(strName = 'NYSE'):
		exchange_timezones = {'NYSE': 'America/New_York','SZSE': 'Asia/Shanghai'}
		if strName not in exchange_timezones:
			raise ValueError(f'Unsupported exchange: {strName}')
		now_exchange = datetime.now(ZoneInfo(exchange_timezones[strName]))
		return now_exchange.hour * 100 + now_exchange.minute

	@staticmethod
	def IsChinaMarketOpen():
		iTime = PalmmicroStock.GetExchangeTime('SZSE')
		if iTime >= 915 and iTime < 1130:
			return True
		elif iTime >= 1300 and iTime < 1500:
			return True
		return False

	@staticmethod
	def IsMarketOpen():
		iTime = PalmmicroStock.GetExchangeTime()	
		if iTime >= 930 and iTime < 1600:
			return True
		return False
	

#新浪股票类, 继承自 PalmmicroStock, 使用新浪接口返回的原始数据字符串进行初始化, 格式如: 'var hq_str_sh600036="招商银行,36.50,36.48,...";'
class SinaStock(PalmmicroStock):
	arStock = {}

	def __init__(self, data_str):
		strSymbol, strName = self.ParseSymbol(data_str)
		super().__init__(strSymbol, strName)
		self.UpdateData(data_str)

	def Update(self, data_str: str) -> None:
		strSymbol, _ = self.ParseSymbol(data_str)
		if strSymbol == self.GetSymbol():
			self.UpdateData(data_str)

	@staticmethod
	def ParseSymbol(data_str):
		strSinaSymbol = 'unknown'
		strSymbol = 'errorsymbol'
		# 提取股票代码(从 var hq_str_ 后面截取)
		strCodeStart = 'var hq_str_'
		iCodeStart = data_str.find(strCodeStart)
		iStart = data_str.find('"')
		if iCodeStart != -1 and iStart != -1:
			code_part = data_str[iCodeStart + len(strCodeStart):iStart - 1]
			if code_part:
				if code_part.startswith('fx_'):
					strSymbol = code_part[-3:].upper()	# 'CNY'
				elif PalmmicroStock.IsFutureSymbol(code_part) or code_part.startswith('nf_'):
					strSymbol = code_part				# 'hf_CL, nf_AG0'
				elif code_part.startswith('gb_'):
					strSymbol = code_part[3:].upper()	# 'XOP'
				else:
					strSymbol = code_part.upper()		# 'SZ162411'
				strSinaSymbol = code_part
		return strSymbol, strSinaSymbol

	def __set_price_and_size(self, parts, last, buyp = None, sellp = None, buyv = None, sellv = None):
		self.SetPrice(float(parts[last]))
		if buyp is not None:
			self.SetPrice(float(parts[buyp]), 'BUY')
		if sellp is not None:
			self.SetPrice(float(parts[sellp]), 'SELL')
		if buyv is not None:
			self.SetSize(int(parts[buyv]), 'BUY')
		if sellv is not None:
			self.SetSize(int(parts[sellv]), 'SELL')

	def UpdateData(self, data_str):
		# 提取引号内的数据
		start = data_str.find('"')
		end = data_str.rfind('"')
		if start != -1 and end != -1 and start < end:
			data_content = data_str[start + 1:end]
			if data_content:
				# 分割数据
				strSinaSymbol = self.GetName()
				parts = data_content.split(',')
				if strSinaSymbol.startswith('fx_'):
					self.__set_price_and_size(parts, 8)
				elif self.IsFutureSymbol(strSinaSymbol):
					self.__set_price_and_size(parts, 0, 2, 3, 10, 11)
				elif strSinaSymbol.startswith('nf_'):
					self.__set_price_and_size(parts, 8, 6, 7, 11, 12)
				elif strSinaSymbol.startswith('gb_'):
					self.__set_price_and_size(parts, 1)
				else:
					if len(parts) >= 32:
						self.__set_price_and_size(parts, 3, 6, 7, 10, 20)
	
	@staticmethod
	def FetchData(strSymbols: str):
		strUrl = f'http://hq.sinajs.cn/list={strSymbols}'
		try:
			response = requests.get(strUrl, headers={'Referer': 'https://finance.sina.com.cn'})
			if response.status_code == 200:
				return response.text.split("\n")
			else:
				print('Failed to send sina request. Status code:', response.status_code)
		except requests.exceptions.RequestException as e:
			print('FetchSinaData error:', e)
		return False

	@classmethod
	def TaskLoop(cls, strSymbols):
		arLine = cls.FetchData(strSymbols)
		if arLine:
			for strLine in arLine:
				strSymbol, _ = cls.ParseSymbol(strLine)
				if strSymbol not in cls.arStock.keys():
					cls.arStock[strSymbol] = SinaStock(strLine)
				cls.arStock[strSymbol].UpdateData(strLine)
		#print(PalmmicroTask.GetThreadsDataFrame())

	@classmethod
	def TaskInit(cls, strSymbols: str = 'fx_susdcny', interval: int = 19):
		strSymbols += ',' + ','.join(cls.GetFutureSymbols())
		cls.task = PalmmicroTask(cls.__name__, cls.TaskLoop, interval, (strSymbols, ))
		cls.task.start()
		return cls.arStock
	
	@classmethod
	def TaskFree(cls):
		cls.task.stop()

	@classmethod
	def GetFutureSymbols(cls):
		return ['nf_AG0', 'nf_M0']


class TdxStock(PalmmicroStock):
	arStock = {}
	tq = None
	tqconst = None
	my_account = None

	def __init__(self, strName):
		super().__init__(self.ConvertTdxSymbol(strName), strName)

	def Update(self) -> None:
		try:
			if self.tq is not None:
				data_dict = self.tq.get_market_snapshot(self.GetName(), ['ErrorId', 'Now', 'Buyp', 'Buyv', 'Sellp', 'Sellv'])
		except Exception as e:
			print(f'tq.get_market_snapshot异常: {e}')
			return
		#print(data_dict)
		if data_dict.get('ErrorId') == '0':	
			self.SetPrice(float(data_dict['Buyp'][0]), 'BUY')
			self.SetPrice(float(data_dict['Sellp'][0]), 'SELL')
			self.SetPrice(float(data_dict['Now']))
			iBuy = int(data_dict['Buyv'][0])
			iSell = int(data_dict['Sellv'][0])
			if self.IsSymbolA(self.GetSymbol()):
				iBuy *= 100
				iSell *= 100
				iBuy -= 50
				iSell -= 50
			self.SetSize(iBuy, 'BUY')
			self.SetSize(iSell, 'SELL')
		
	@staticmethod
	def ConvertTdxSymbol(strSymbol: str) -> str:
		strSymbol = strSymbol.strip()				# 去除前后空格
		if '.' in strSymbol:						# 如果包含 '.' 则分割
			parts = strSymbol.split('.')
			if len(parts) == 2:
				symbol = parts[0]					# 股票代码部分
				market = parts[1].upper()			# 市场部分, 转为大写
				if market in ['SH', 'SZ', 'BJ']:	# 如果市场代码是 SH 或 SZ, 返回市场+代码格式
					return f'{market}{symbol}'
				elif strSymbol == 'AGL8.SHF':
					return 'nf_AG0'
				elif strSymbol == 'USDCNY.OT':
					return 'CNY'
		return strSymbol							# 无法识别格式, 返回原字符串

	""" 
	#从通达信拿汇率或者期货数据时才需要
	@staticmethod
	def ConvertToTdxName(strSymbol: str) -> str:
		#strSymbol = strSymbol.strip().upper()		# 去除前后空格
		if PalmmicroStock.IsSymbolA(strSymbol):
			market = strSymbol[:2]
			symbol = strSymbol[2:]
			return f'{symbol}.{market}'
		elif strSymbol == 'CNY':
			return 'USDCNY.OT'
		elif strSymbol == 'nf_AG0':
			return 'AGL8.SHF'
		return strSymbol							# 无法识别格式, 返回原字符串
	"""

	@classmethod
	def TqInit(cls, strPath: str = 'C:/new_tdx64/PYPlugins/user', strArbitrageBlock: str = 'PLMM'):
		sys.path.append(strPath)
		try:
			from tqcenter import tq, tqconst	# type: ignore
			tq.initialize(__file__)
			cls.tq = tq
			cls.tqconst = tqconst
		except ImportError:
			print('⚠️ tqcenter 模块不存在, TQ 功能不可用')
		except RuntimeError as e:
			print(f'⚠️ TQ 初始化失败: {e}')
		except SystemExit:
			# ErrorId=20 导致的退出
			print('⚠️ TQ 检测到致命错误')
			# 这里程序会退出, 所以后续代码不会执行
		except Exception as e:
			print(f'⚠️ TQ 未知错误: {e}')
		# 后续使用
		if cls.tq is None:
			return None
		#match_stkinfo = tq.get_match_stkinfo('USDCNY')
		#print(match_stkinfo)
		block_stocks = tq.get_stock_list_in_sector(strArbitrageBlock, 1)
		if len(block_stocks) > 0:
			ar = []
			for strName in block_stocks:
				stock = TdxStock(strName)
				strSymbol = stock.GetSymbol()
				cls.arStock[strSymbol] = stock
				ar.append(strName)
			sub_hq = tq.subscribe_hq(ar, cls.TqCallback)
			cls.TqDebug(sub_hq)
		if 'test' in strPath:
			cls.TqGetAccount()
			cls.TqGetPosition()
			cls.TqGetAsset()
			cls.TqPlaceOrder()
		return cls.arStock

	@classmethod
	def TqHasGrid(cls):
		if cls.tq is not None:
			block_stocks = cls.tq.get_stock_list_in_sector('GRID', 1)
			if len(block_stocks) > 0:
				return True
		return False

	@classmethod
	def TqGetAccount(cls):
		if cls.tq is not None:
			# account 留空，自动使用当前登录账户
			cls.my_account = cls.tq.stock_account()
			print(f'资金账户句柄: {cls.my_account}')

	@classmethod
	def TqGetPosition(cls):
		if cls.tq is not None:
			# 查询持仓
			positions = cls.tq.query_stock_positions(cls.my_account)
			print("持仓信息:", positions)

	@classmethod
	def TqGetAsset(cls):
		if cls.tq is not None:
			# 查询资金
			asset = cls.tq.query_stock_asset(cls.my_account)
			print("资金信息:", asset)

	@classmethod
	def TqPlaceOrder(cls, strSymbol = '600104.SH', strType = 'SELL', fPrice = 9.96, iVolume = 100):
		if cls.tq is not None and cls.tqconst is not None:
			# 下单：notify=0
			if strType == 'BUY':
				order_type = cls.tqconst.STOCK_BUY
			else:
				order_type = cls.tqconst.STOCK_SELL
			order_res = cls.tq.order_stock(cls.my_account, strSymbol, order_type, iVolume, cls.tqconst.PRICE_MY, fPrice, 0)
			print(order_res)

	@classmethod
	def TqFree(cls):
		if cls.tq is not None:
			cls.tq.close()
			cls.tq = None

	@classmethod
	def TqDebug(cls, strDebug: str) -> None:
		if cls.tq is not None:
			try:
				result = cls.tq.send_message(strDebug)
				if not result:
					cls.tq.initialize(__file__)
			except Exception as e:
				print(f'TqDebug异常: {e}')
				cls.tq.initialize(__file__)

	"""
	@classmethod
	def _refresh_cache(cls, strMarket):
		try:
			cache = tq.refresh_cache(strMarket, True)
		except Exception as e:
			print(f'_refresh_cache异常: {e}')
			return
		cache_json = json.loads(cache)
		if cache_json['ErrorId'] != '0':
			print(strMarket, cache_json['Error'])
	"""

	@classmethod
	def TqCallback(cls, data_str):
		code_json = json.loads(data_str)
		strSymbol = cls.ConvertTdxSymbol(code_json.get('Code'))
		cls.arStock[strSymbol].Update()
		"""
		#cls._refresh_cache('AG')
		#cls._refresh_cache('QH')
		"""


class PalmmicroWrapper(EWrapper):
	arFutureDict = {}

	def __init__(self, client, arSymbol = None, arGridSymbol = []):
		self.client = client
		if arSymbol is not None:
			self.arSymbol = []
			for strSymbol in arSymbol:
				if PalmmicroStock.IsFutureSymbol(strSymbol):
					self.arSymbol.append(self.arFutureDict[strSymbol])
				else:
					self.arSymbol.append(strSymbol)
			self.arGridSymbol = arGridSymbol
			for strSymbol in arGridSymbol:
				if strSymbol not in self.arSymbol:
					self.arSymbol.append(strSymbol)
			self.arStock = {}
			self.arGridStock = {}
			self.filled_queue = queue.Queue()      # 存 executionDetailsProtoBuf 中的 orderId 和其它数据
			self.cancelled_queue = queue.Queue()   # 存 orderStatusProtoBuf 中 Cancelled/ApiCancelled 的 orderId
			self.lock = threading.Lock()			

	@classmethod
	def GetSymbolDisplay(cls, strSymbol):
		if PalmmicroStock.IsFutureSymbol(strSymbol):
			return cls.arFutureDict[strSymbol]
		return strSymbol

	@staticmethod
	def MatchFutureSymbol(strSymbol):
		return re.match(r'([A-Za-z]+|\d+[A-Za-z]+)(20\d{4})', strSymbol)

	def nextValidId(self, orderId: int):
		self.iOrderId = orderId
		self.iRequestId = 0
		self.arContract = {}
		for strSymbol in self.arSymbol:
			contract = Contract()
			m = self.MatchFutureSymbol(strSymbol)
			if m is not None:
				strPrefix, strDate = m.groups()
				contract.secType = 'FUT'
				if strPrefix.endswith('CL'):
					contract.exchange = 'NYMEX'
				elif strPrefix.endswith('GC') or strPrefix == '1OZ':
					contract.exchange = 'COMEX'
				elif strPrefix.endswith('ES') or strPrefix.endswith('NQ'):
					contract.exchange = 'CME'
				contract.lastTradeDateOrContractMonth = strDate
			else:
				strPrefix = strSymbol
				if strSymbol == 'SPX':
					contract.secType = 'IND'
					contract.exchange = 'CBOE'
				else:
					contract.secType = 'STK'
					contract.exchange = 'SMART'
			contract.symbol = strPrefix
			contract.currency = 'USD'
			self.arContract[strSymbol] = contract
			self.iRequestId += 1
			self.arStock[self.iRequestId] = IbkrStock(strSymbol)
			if strSymbol in self.arGridSymbol:
				self.arGridStock[self.iRequestId] = IbkrStock(strSymbol)
			#self.client.reqMktData(self.iRequestId, contract, '233', False, False, [])
			self.client.reqMktData(self.iRequestId, contract, '', False, False, [])

	def error(self, reqId, errorCode, errorString, *args):
		#print('Error:', reqId, errorCode, errorString)
		#if args:
			#TdxStock.TqDebug(args[0])
		...

	def errorProtoBuf(self, errorMessageProto): # id: -1, errorTime: 1797434365110, errorCode: 2108, errorMsg: "Market data farm connection is inactive but should be available upon demand.usopt.nj"
		TdxStock.TqDebug(errorMessageProto.errorMsg)

	def connectionClosed(self):
		TdxStock.TqDebug('IB连接已关闭')

	def tickGeneric(self, reqId, tickType, value):
		# 按 tickType 过滤你关心的字段, 例如：
		# 46 = Shortable, 49 = Halted, 23 = OptionHistoricalVol
		#print(f"Generic Tick - ReqId: {reqId}, Type: {tickType}, Value: {value}")
		...

	def tickGenericProtoBuf(self, tickGenericProto):
		...

	def tickReqParams(self, tickerId: int, minTick: float, bboExchange: str, snapshotPermissions: int):
		# 如果需要解析交易所代码, 可以保存 bboExchange, 后续配合 reqSmartComponents 使用
		...

	def tickReqParamsProtoBuf(self, tickReqParamsProto):
		...

	def _setPrice(self, reqId, price, strType: str = 'LAST'):
		self.arStock[reqId].SetPrice(price, strType)
		grid_stock = self.arGridStock.get(reqId)
		if grid_stock is not None:
			grid_stock.SetPrice(price, strType)
		
	def tickPrice(self, reqId, tickType, price, attrib):
		if price > 0.0:
			if tickType == 1:  # Bid price
				self._setPrice(reqId, price, 'BUY')
			elif tickType == 2:  # Ask price
				self._setPrice(reqId, price, 'SELL')
			elif tickType == 4: # Last price
				self._setPrice(reqId, price)

	def tickPriceProtoBuf(self, tickPriceProto):
		...

	def _setSize(self, reqId, size, strType: str):
		iSize = int(size)
		self.arStock[reqId].SetSize(iSize, strType)
		grid_stock = self.arGridStock.get(reqId)
		if grid_stock is not None:
			grid_stock.SetSize(iSize, strType)

	def tickSize(self, reqId, tickType, size):
		if tickType == 0:  # Bid size
			self._setSize(reqId, size, 'BUY')
		elif tickType == 3:  # Ask size
			self._setSize(reqId, size, 'SELL')

	def tickSizeProtoBuf(self, tickSizeProto):
		...
    
	def tickString(self, reqId, tickType, value):
		stock = self.arStock[reqId]
		if tickType == 48:  # RT_VOLUME
			arParts = value.split(';')
			if len(arParts) >= 6 and arParts[4] != '': 
				fPrice = float(arParts[4])
				(strSymbol, fOld), = stock.GetNamePrice('VWAP').items()
				if strSymbol.startswith('MES') or strSymbol.startswith('MNQ'):
					fPrice = round(4.0 * fPrice) / 4.0
				fPrice = round(fPrice, 2)
				if fOld is None or abs(fPrice - fOld) > 0.005:
					stock.SetPrice(fPrice, 'VWAP')
					#print(strSymbol, 'VWAP', fPrice)
		else:
			...
			#print(stock.GetName(), value, tickType)

	def tickStringProtoBuf(self, tickStringProto):
		...

	def marketDataType(self, reqId: int, marketDataType: int):
		if marketDataType != 1:
			stock = self.arStock[reqId]
			print(stock.GetName(), '无实时数据')

	def updateMarketDataTypeProtoBuf(self, marketDataTypeProto):
		stock = self.arStock[marketDataTypeProto.reqId]
		if marketDataTypeProto.marketDataType != 1:
			# 1 = 实时, 2 = 冻结, 3 = 延迟, 4 = 延迟冻结
			print(stock.GetName(), marketDataTypeProto.marketDataType)

	def orderStatus(self, orderId: int, status: str, filled: Decimal, remaining: Decimal, avgFillPrice: float, permId: int, parentId: int, lastFillPrice: float, clientId: int, whyHeld: str, mktCapPrice: float):
		...

	def orderStatusProtoBuf(self, orderStatusProto):
		# 忽略 Submitted 等中间状态, 避免刷屏
		# if orderStatusProto.status == 'Submitted':
			#return
		# 只对撤单做处理
		if orderStatusProto.status in ('Cancelled', 'ApiCancelled'):
			with self.lock:
				self.cancelled_queue.put(orderStatusProto.orderId)			
				#self.cancelled_queue.append(orderStatusProto.orderId)

	def openOrder(self, orderId: int, contract: Contract, order: Order, orderState: OrderState):
		...

	def openOrderProtoBuf(self, openOrderProto):
		...

	def commissionAndFeesReport(self, commissionAndFeesReport):
		...

	def commissionAndFeesReportProtoBuf(self, commissionAndFeesReportProto):
        # 提取字段
		exec_id = commissionAndFeesReportProto.execId
		commission = commissionAndFeesReportProto.commissionAndFees
		currency = commissionAndFeesReportProto.currency
		print(f'执行ID: {exec_id}, 佣金: {commission} {currency}')


	def execDetails(self, reqId: int, contract: Contract, execution: Execution):
		...

	def executionDetailsProtoBuf(self, executionDetailsProto):
		execution = executionDetailsProto.execution
		# 只取需要的字段，存成字典，避免把整个 Protobuf 对象长期留在队列里
		filled_info = {'orderId': execution.orderId,
					   'cumQty': execution.cumQty,
					  }
		with self.lock:
			self.filled_queue.put(filled_info)		
			# self.filled_queue.append(filled_info)
		"""
		# reqId: 请求ID。reqExecutions 请求时为传入的请求ID; TWS 主动推送的实时成交回报时为 -1
		print(f"reqId: {executionDetailsProto.reqId}")
		# ==================== Contract 合约字段 ====================
		# conId: 合约的唯一数字ID(IB 内部标识)
		print(f"conId: {contract.conId}")
		# symbol: 合约的标的代码, 如 MES
		print(f"symbol: {contract.symbol}")
		# secType: 证券类型, 如 FUT(期货)、STK(股票)、OPT(期权)、CASH(外汇)
		print(f"secType: {contract.secType}")
		# lastTradeDateOrContractMonth: 最后交易日或合约月份, 期货/期权格式为 YYYYMMDD, 如 20270319
		print(f"lastTradeDateOrContractMonth: {contract.lastTradeDateOrContractMonth}")
		# strike: 行权价, 仅期权有意义; 非期权为 0
		print(f"strike: {contract.strike}")
		# right: 期权方向, C=看涨(Call), P=看跌(Put); 非期权为空(Protobuf 中未出现即默认空串)
		print(f"right: {contract.right}")
		# multiplier: 合约乘数, 如 MES 为 5(每点 5 美元)
		print(f"multiplier: {contract.multiplier}")
		# exchange: 合约上市/交易的主要交易所, 如 CME
		print(f"exchange: {contract.exchange}")
		# primaryExchange: 主要交易所(用于股票路由区分); 期货常为空
		print(f"primaryExchange: {contract.primaryExchange}")
		# currency: 合约计价货币, 如 USD
		print(f"currency: {contract.currency}")
		# localSymbol: 交易所本地代码, 如 MESH7(MES + 2027年3月 + H7)
		print(f"localSymbol: {contract.localSymbol}")
		# tradingClass: 交易类别, 用于区分同一标的的不同产品系列, 如 MES
		print(f"tradingClass: {contract.tradingClass}")
		# ==================== Execution 执行字段 ====================
		# orderId: 订单ID(同一 clientId 内唯一), 如 127
		print(f"orderId: {execution.orderId}")
		# execId: 成交的唯一ID, 用于关联 commissionAndFeesReport 等后续回报
		print(f"execId: {execution.execId}")
		# time: 成交时间, 格式 "YYYYMMDD HH:MM:SS 时区", 如 20261216 14:34:56 US/Central
		print(f"time: {execution.time}")
		# acctNumber: 成交所属账户号, 如 U9000088(对应消息中的 Account)
		print(f"acctNumber: {execution.acctNumber}")
		# exchange: 实际成交的交易所, 如 CME
		print(f"exchange: {execution.exchange}")
		# side: 买卖方向, BOT=买入, SLD=卖出
		print(f"side: {execution.side}")
		# shares: 本次成交数量(Protobuf 中为字符串类型), 如 "1"
		print(f"shares: {execution.shares}")
		# price: 本次成交价格, 如 7045
		print(f"price: {execution.price}")
		# permId: 成交的永久ID(IB 分配, 跨会话稳定), 用于去重/对账
		print(f"permId: {execution.permId}")
		# clientId: 发起该订单的客户端ID, 如 2
		print(f"clientId: {execution.clientId}")
		# cumQty: 该订单累计已成交数量(字符串类型), 如 "1"
		print(f"cumQty: {execution.cumQty}")
		# avgPrice: 该订单累计成交均价, 如 7045
		print(f"avgPrice: {execution.avgPrice}")
		# lastLiquidity: 最近流动性类型, 1=添加流动性(被动挂单成交), 2=移除流动性(主动吃单)
		print(f"lastLiquidity: {execution.lastLiquidity}")
		# optExerciseOrLapseType: 期权行权/作废类型, -1/None=不适用; 期权相关成交时才有值
		print(f"optExerciseOrLapseType: {execution.optExerciseOrLapseType}")
		"""

	def FreeMktData(self):
		for iRequestId in self.arStock.keys():
			self.client.cancelMktData(iRequestId)

	def GetStocks(self):
		return self.arStock

	def GetGridStocks(self):
		return self.arGridStock

	def GetLock(self):
		return self.lock

	def GetFilledQueue(self):
		return self.filled_queue

	def GetCancelledQueue(self):
		return self.cancelled_queue

	def ClearQueues(self):
		# 安全清空 filled_queue 和 cancelled_queue
		with self.lock:
			for q in (self.filled_queue, self.cancelled_queue):
				try:
					while True:
						q.get_nowait()
				except queue.Empty:
					...	# 队列已空	

	def CallPlaceOrder(self, strSymbol, fPrice, iSize, strAction, iOrderId = -1):
		contract = self.arContract[strSymbol]
		order = Order()
		order.action = strAction
		order.totalQuantity = iSize
		order.orderType = 'LMT'
		order.lmtPrice = fPrice
		order.tif = 'DAY'
		if self.MatchFutureSymbol(strSymbol) is None:
			order.outsideRth = True
			order.includeEarly = True
		if iOrderId == -1:
			iOrderId = self.iOrderId
			self.iOrderId += 1
		self.client.placeOrder(iOrderId, contract, order)
		time.sleep(1)
		return iOrderId

	"""
	@staticmethod
	def GetStockContractExchange():
		iTime = PalmmicroStock.GetExchangeTime()
		if iTime >= 2000 and iTime < 2100:
			return 'EARLY'
		return 'SMART'
	"""


class IbkrStock(PalmmicroStock):
	def __init__(self, strName):
		strSymbol = strName
		for strKey, strContract in PalmmicroWrapper.arFutureDict.items():
			# 用合约代码的前缀匹配, 如 'MCL202702' 的前缀 'MCL'
			m = PalmmicroWrapper.MatchFutureSymbol(strContract)
			if m and strName.startswith(m.group(1)):
				strSymbol = strKey
				break
		super().__init__(strSymbol, strName)

	def GetNamePrice(self, strType: str = 'LAST') -> Dict[str, float]:
		(_, fPrice), = self.GetSymbolPrice(strType).items()
		return {self.GetName(): fPrice}

	@classmethod
	def GetGridStocks(cls):
		return cls.client.wrapper.GetGridStocks()

	@classmethod
	def GetLock(cls):
		return cls.client.wrapper.GetLock()

	@classmethod
	def GetFilledQueue(cls):
		return cls.client.wrapper.GetFilledQueue()

	@classmethod
	def GetCancelledQueue(cls):
		return cls.client.wrapper.GetCancelledQueue()

	@classmethod
	def ClearQueues(cls):
		return cls.client.wrapper.ClearQueues()

	@classmethod
	def InitAPI(cls, arSymbol, arGridSymbol, port = 7497, id = 2):	# arMapping from PalmmicroAPI.GetMapping(), usually id 0 for master API, 1 for excel
		logging.getLogger('ibapi').setLevel(logging.ERROR)
		cls.client = EClient(PalmmicroWrapper(None))
		cls.client.wrapper = PalmmicroWrapper(cls.client, arSymbol, arGridSymbol)
		cls.client.connect('127.0.0.1', port, clientId = id)
		cls.ib_thread = threading.Thread(target = cls.client.run, daemon = True, name = f'{cls.__name__}-{port}-{id}')
		cls.ib_thread.start()
		return cls.client.wrapper.GetStocks()

	@classmethod
	def FreeAPI(cls):
		cls.client.wrapper.FreeMktData()
		cls.client.disconnect()
		if cls.ib_thread.is_alive():
			cls.ib_thread.join(timeout = 5)

	@classmethod
	def PlaceOrder(cls, strSymbol, fPrice, iSize, strAction, iOrderId = -1):
		return cls.client.wrapper.CallPlaceOrder(strSymbol, fPrice, iSize, strAction, iOrderId)
